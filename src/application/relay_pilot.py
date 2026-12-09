"""Connect the scoped service engine to customer chat and the existing mail inbox."""

from datetime import datetime, timezone
import json
import logging
import re

from src.application import p7_m2_chat_policy as legacy
from src.application import p7_m2_service_facts as service
from src.application import relay_intelligence as intelligence
from src.application.p5b8_product import make_run
from src.application.p7_m2_chat import Chat, now
from src.domain.contracts import EmailInput, digest, idempotency_key

LOGGER = logging.getLogger(__name__)


def locale_for(turns):
    return "en" if all(turn.isascii() for turn in turns) else "zh"


def read_context(provider, identity, email, turns, phase, order, material, provisional, edited=None):
    plan, analysis, initial, issue = None, None, None, None
    try:
        plan, initial = intelligence.analyze(provider, identity, turns, phase)
        analysis = intelligence.projection(plan, order)
    except Exception as failure:
        issue = type(failure).__name__
        LOGGER.info("Pilot interpretation unavailable (%s)", issue)
        analysis = legacy.fallback_analysis(email, scoped=True)
    facts = intelligence.checks(order, turns, plan, material, provisional=provisional)
    # The shipment tool describes the outbound parcel only. For refunds no
    # reverse-logistics scan is available in the current database snapshot.
    if any(fact["key"]=="refund" for fact in facts) and re.search(r"退回|退件|退货|returned|sent.*back",turns[-1],re.I):
        facts=[fact for fact in facts if fact["key"] not in ("delivery","eligibility","policy")]
    decision = intelligence.choose_route(order, turns, plan, facts, material, edited=edited)
    locale = plan.locale if plan else locale_for(turns)
    return dict(analysis=analysis, plan=plan.model_dump() if plan else None,
                analysis_run=initial, analysis_issue=issue, service_facts=facts, decision=decision, locale=locale)


def draft(provider, identity, trace, turns, phase, channel, subject=None):
    facts, decision, locale = trace["service_facts"], trace["decision"], trace["locale"]
    outcome, failure = None, None
    try:
        outcome = intelligence.compose(provider, identity, turns, facts, phase, route=decision,
                                       locale=locale, channel=channel, subject=subject)
        text = outcome["raw"].strip()
        failure = intelligence.stop_reason(text, turns, facts)
        if failure=="invented_channel":
            cleaned=intelligence.remove_invented_route(text)
            if cleaned and not intelligence.stop_reason(cleaned,turns,facts):
                trace["removed_unsupported_channel"]=True
                text, failure = cleaned, None
    except Exception as error:
        failure = type(error).__name__
    if failure:
        text = intelligence.safe_reply(facts, decision, locale)
    trace.update(reply=text, output_issue=failure, reply_run=outcome,
                 service_result="partly_answered" if failure else
                 {"confirm":"confirm","human":"human","bind":"bind"}.get(decision["route"],"answered"))


class RelayPilotChat(Chat):
    def run_turn(self, session, operation, object_id, scope):
        if self.provider is None:
            return super().run_turn(session, operation, object_id, scope)
        trace = dict(operation=operation, object=object_id, start=now(), live=True, build=intelligence.BUILD)
        order = self.orders.get(object_id)
        turns = scope["texts"]
        try:
            if not self.stage(session, operation, object_id, "analyzing", "正在查看这次的问题…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            email = legacy.email_input(session, order["label"] if order else "客户会话", operation, turns)
            first_facts = list(service.read_results(order, turns[-1], intent=scope["intent"], material=scope["material"]))
            for fact in first_facts:
                if not self.publish_fact(session, operation, object_id, fact):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            ident = f"customer:{session}:{operation}"
            trace.update(read_context(self.provider, ident, email, turns, self.phase, order, scope["material"],
                                      first_facts, edited=scope["intent"]))
            published={digest(fact) for fact in first_facts}
            for fact in trace["service_facts"]:
                if digest(fact) not in published and not self.publish_fact(session, operation, object_id, fact):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            if not self.stage(session, operation, object_id, "generating", "正在整理答复…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            draft(self.provider,ident,trace,turns,self.phase,"chat")
            if trace["analysis_run"]:
                trace["analysis_id"] = trace["analysis_run"]["request_id"]
        except Exception as error:
            LOGGER.info("Retail service turn unavailable (%s)", type(error).__name__)
            trace.update(error=type(error).__name__, reply=intelligence.safe_reply(
                trace.get("service_facts",[]),trace.get("decision",{"route":"general"}),locale_for(turns)))
        self.finish_turn(session, operation, object_id, scope, trace)


def quality_with_verified_dates(inherited, run, data, reply, accepted):
    result=inherited(run,data,reply,accepted)
    trace=run.metadata.get("relay_pilot")
    if not trace or not reply:
        return result
    dates={stamp for fact in trace["service_facts"] if fact["key"]=="refund"
           for stamp in intelligence.DATE.findall(fact["text"])}
    if not dates:
        return result
    excluded=[]
    for finding in result["findings"]:
        quote=finding["quote"]
        if finding["code"]!="unverified_contact_channel" or quote not in dates:
            continue
        context=rf"(?:更新(?:时间|日期)?(?:是|为|于)?|updated (?:on|at))\s*{quote}"
        hits=re.findall(context,reply,re.I)
        if hits and len(hits)==reply.count(quote):
            excluded.append(finding)
    if not excluded:
        return result
    remaining=[item for item in result["findings"] if item not in excluded]
    status="blocked" if any(item["severity"]=="block" for item in remaining) else "review_required"
    return dict(result,findings=remaining,status=status,verified_record_dates=[item["quote"] for item in excluded])


class RelayPilotMail:
    def __init__(self, provider, orders, cases, phase):
        self.provider=provider
        self.orders=orders
        self.phase=phase
        self.cases={(row["subject"],"\n".join(row["turns"])):row for row in cases if row["channel"]=="email"}

    def status_ui(self):
        report=self.provider.report()
        enabled=bool(self.cases) and not report["sealed"] and report["requests"]<report["request_cap"]
        return dict(enabled=enabled,remaining_requests=report["request_cap"]-report["requests"],
                    remaining_cny=report["fee_cap_cny"]-report["peak_accounted_cny"],
                    provider_cap=report["request_cap"],scope="Relay Store 授权开发样本",
                    halted=None if enabled else "本轮付费派发关闭")

    def generate_ui(self, subject, body, operation_id):
        case=self.cases.get((subject,body))
        if case is None:
            raise PermissionError("This pilot accepts only approved casebook emails")
        email=EmailInput(email_id=f"relay-{case['id']}-{operation_id}",subject=subject,body=body)
        order=self.orders[case["order_id"]]
        first=list(service.read_results(order,body))
        ident=f"mail:{case['id']}:{operation_id}"
        trace=read_context(self.provider,ident,email,[body],self.phase,order,None,first)
        draft(self.provider,ident,trace,[body],self.phase,"email",subject)
        started=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        analysis, reply = trace["analysis_run"], trace["reply_run"]
        rid=reply["request_id"] if reply else digest([ident, body])
        result=make_run(dict(email=email.model_dump(),analysis=dict(data=trace["analysis"],
            call=dict(run_id=analysis["request_id"] if analysis else rid)),
            replies={"A_GUIDED":dict(reply=trace["reply"],runtime=dict(facts=[],events=[]),call=dict(
                run_id=rid,raw=json.dumps(dict(reply=trace["reply"]),ensure_ascii=False),
                elapsed_ms=reply["elapsed_ms"] if reply else 0.0,
                metadata=dict(dispatch_at=started,provider_body_deltas=reply["body_deltas"] if reply else 0)))},
            dataset_role="SOURCE_GROUNDED_DEVELOPMENT",annotation_status="AI_PROVISIONAL_NOT_HUMAN_GOLD"))
        config=result.config.model_copy(update=dict(prompt_version=intelligence.BUILD,
            parameters=dict(result.config.parameters,arm="Relay Store 候选",product_build=intelligence.BUILD,
                            product_transport="bounded_deepseek",source="relay_pilot_mail")))
        return result.model_copy(update=dict(config=config,cohort_id=config.cohort_id,
             idempotency_key=idempotency_key(email,config),metadata=dict(result.metadata,relay_pilot=trace)))
