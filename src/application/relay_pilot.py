"""Connect the scoped service engine to customer chat and the existing mail inbox."""

from datetime import datetime, timezone
import json
import logging
import re

from src.application import p7_m2_chat_policy as legacy
from src.application import p7_m2_service_facts as original_facts
from src.application import relay_service
from src.application.mail_threads import assemble_context
from src.application.relay_corpus import CONTACT
from src.infrastructure.relay_ledger import BudgetStopped
from src.application import relay_intelligence as intelligence
from src.application.p5b8_product import make_run
from src.application.p7_m2_chat import Chat, now
from src.domain.contracts import EmailInput, digest, idempotency_key

LOGGER = logging.getLogger(__name__)
NO_PHOTO = re.compile(r"(?:没法|不能|无法|没人能|拍不了).{0,16}(?:拍|照|上传)"
                      r"|(?:can't|cannot|unable to).{0,18}(?:photo|upload)", re.I)
DISPATCH_NOTICE = r"(?:shipping (?:email|notice|notification)|dispatch notice)"
NOTICE_TIMING_UNKNOWN = re.compile(
    rf"(?:^|(?<=[.!?\n]))[ \t]*(?:I|we) can(?:not|['’]t) (?:confirm|verify) "
    rf"(?:from the order record )?whether (?:a|the|any) {DISPATCH_NOTICE} (?:was|has been) sent "
    rf"(?:or|and) when (?:it|one|(?:a|the) {DISPATCH_NOTICE}) will arrive(?=[.!?](?:\s|$)|$)",
    re.I,
)


def locale_for(turns):
    return "zh" if any(re.search(r"[\u3400-\u9fff]", turn) for turn in turns) else "en"


def read_context(provider, identity, email, turns, phase, order, material, *,
                 channel, subject=None, strict=False, staff_replies=(), edited=None, grounded=False, lifecycle=False,
                 evidence_store=None, service_planning=False, complaint_management=False, bound_reads=False):
    locale = locale_for(turns[-1:])
    try:
        plan, interpretation = intelligence.analyze(provider, identity, turns, phase, order=order, subject=subject,
                                                       staff_replies=staff_replies, grounded=grounded, lifecycle=lifecycle,
                                                       service_planning=service_planning,
                                                       complaint_management=complaint_management)
    except intelligence.InterpretationRejected as failure:
        plan, interpretation, issue = None, failure.response, "interpretation_rejected"
    except BudgetStopped:
        if strict:
            raise
        plan, interpretation, issue = None, None, "provider_stopped"
    except Exception as failure:
        if strict:
            raise
        plan, interpretation, issue = None, None, type(failure).__name__
        LOGGER.info("Relay interpretation unavailable (%s)", issue)
    else:
        issue = None
    if plan is None:
        analysis = legacy.fallback_analysis(email, scoped=True)
        # The fallback can read straightforward states. It never proposes an operation.
        facts = [f for f in original_facts.read_results(order, turns[-1], material=material)
                 if f["key"] in ("refund", "delivery", "order")]
        decision = dict(route="direct" if facts else "general")
    else:
        if channel == "email":
            plan = intelligence.recover_statement_need(plan, turns[-1])
        analysis = intelligence.projection(plan, order)
        locale = plan.locale
        unavailable = bool(plan.material_unavailable_quote or any(
            NO_PHOTO.search(t) or legacy.DECLINED.search(t) for t in turns)
            or (material and material["status"] == "unavailable"))
        facts, decision = relay_service.serve(order, plan.needs, material=material, unavailable=unavailable,
            human_requested=legacy.explicit_human_request(turns[-1]), edited=edited, current_text=turns[-1],
            service_complaint_quotes=[i.evidence for i in plan.issues
                                      if i.kind == "complaint" and i.source in ("support", "store")
                                      and getattr(i, "state", "current") == "current"])
    if evidence_store is not None and service_planning:
        from src.application.relay_service_plan import finalize

        facts, decision = finalize(evidence_store, order, {}, turns[-1], plan, facts, decision,
                                   channel="email", subject=subject)
    elif evidence_store is not None and plan is not None:
        from src.application.relay_response_fidelity import appointment_lookup

        appointment = appointment_lookup(evidence_store, order, turns[-1], subject=subject)
        if appointment is not None:
            facts.append(appointment)
            # A status lookup and an explicit request to create a service case are different.
            if decision["route"] == "confirm" and not any(n.kind == "complaint" and n.mode == "request"
                                                          for n in plan.needs):
                decision = dict(decision, route="direct", intent=None)
    if hasattr(plan, "_records"):
        from src.application.relay_concerns import resolve as read_concerns
        facts, decision = read_concerns(plan, order, facts, decision, channel, evidence_store, bound_reads)
    trace = dict(analysis=analysis, plan=plan.model_dump() if plan else None,
                analysis_run=interpretation, analysis_issue=issue, service_facts=facts,
                decision=decision, locale=locale)
    if grounded:
        trace["complaint_relations"] = intelligence.complaint_relations(plan, turns)
    if hasattr(plan, "_records"):
        trace["need_links"] = plan._dispositions
    return trace


def draft(provider, identity, trace, turns, phase, channel, subject=None, *, strict=False, staff_replies=(), fidelity=False, order=None, claim_guard=None):
    facts, decision, locale = trace["service_facts"], trace["decision"], trace["locale"]
    outcome, failure = None, trace["analysis_issue"]
    if not failure:
        if (channel == 'email' and decision.get('v4')
                and claim_guard and fidelity and not staff_replies):
            from src.application.relay_v4 import planned_reply
            checked = planned_reply(trace, turns, locale, channel, order)
            if checked:
                trace.update(reply=checked, service_result='answered')
                return
        if channel == "email":
            text = intelligence.billing_facts_reply(trace["plan"], facts, decision, locale)
            source = "billing_facts"
        else:
            text = intelligence.purchased_stock_reply(trace["plan"], facts, decision, locale, turns[-1])
            source = "purchased_stock"
        if text is not None and intelligence.stop_reason(text, turns, facts, route=decision, channel=channel) is None:
            trace.update(reply=text, output_issue=None, reply_run=None, draft_source=source,
                         service_result="answered", read_only_fast_path=True)
            return
    if not failure:
        try:
            options = dict(route=decision, locale=locale, channel=channel, subject=subject, plan=trace["plan"],
                           staff_replies=staff_replies, fidelity=fidelity, claim_contract=claim_guard is not None)
            outcome = intelligence.compose(provider, identity, turns, facts, phase, **options)
            text = outcome["raw"].strip()
            if fidelity:
                from src.application.relay_response_fidelity import adjudicate

                checker = claim_guard or adjudicate
                verdict = checker(text, turns, facts, decision, channel, locale, order)
                trace["fidelity"] = verdict.trace()
                text, failure = verdict.text, verdict.issue
            else:
                failure = intelligence.stop_reason(text, turns, facts, route=decision, channel=channel)
            if failure in intelligence.REWRITE_GUIDANCE:
                # A completed, rejected output can be rewritten once with the same authorized evidence.
                trace.update(first_reply_run=outcome, first_output_issue=failure)
                outcome = intelligence.compose(provider, identity, turns, facts, phase, rewrite=failure, **options)
                text = outcome["raw"].strip()
                if fidelity:
                    verdict = checker(text, turns, facts, decision, channel, locale, order)
                    trace["fidelity_after_rewrite"] = verdict.trace()
                    text, failure = verdict.text, verdict.issue
                else:
                    failure = intelligence.stop_reason(text, turns, facts, route=decision, channel=channel)
        except BudgetStopped:
            if strict:
                raise
            failure = "provider_stopped"
        except Exception as error:
            if strict:
                raise
            failure = type(error).__name__
    if failure:
        text = intelligence.safe_reply(facts, decision, locale, channel)
    trace.update(reply=text, output_issue=failure, reply_run=outcome,
                 service_result="partly_answered" if failure else
                 (decision["route"] if decision["route"] in ("confirm", "human", "bind") else "answered"))


class RelayPilotChat(Chat):
    def run_turn(self, session, operation, object_id, scope):
        if self.provider is None:
            return super().run_turn(session, operation, object_id, scope)
        trace = dict(operation=operation, object=object_id, start=now(), live=True, build=intelligence.BUILD)
        turns = scope["texts"]
        try:
            if not self.stage(session, operation, object_id, "analyzing", "正在查看这次的问题…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            order = self.orders.get(object_id)
            email = legacy.email_input(session, order["label"] if order else "客户会话", operation, turns)
            identity = f"customer:{session}:{operation}"
            trace.update(read_context(self.provider, identity, email, turns, self.phase, order,
                                      scope["material"], channel="chat", edited=scope["intent"]))
            for fact in trace["service_facts"]:
                if not self.publish_fact(session, operation, object_id, fact):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            if not self.stage(session, operation, object_id, "generating", "正在整理答复…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            draft(self.provider, identity, trace, turns, self.phase, "chat")
            if trace["analysis_run"]:
                trace["analysis_id"] = trace["analysis_run"]["request_id"]
        except Exception as error:
            LOGGER.info("Relay service turn unavailable (%s)", type(error).__name__)
            trace.update(error=type(error).__name__, reply=intelligence.safe_reply(
                trace.get("service_facts", []), trace.get("decision", {"route": "general"}), locale_for(turns[-1:])))
        self.finish_turn(session, operation, object_id, scope, trace)

    def verification_summary(self, order, ticket):
        facts = relay_service.staff_facts(order, ticket["intent"], ticket["material"])
        if facts is None:
            return super().verification_summary(order, ticket)
        notes = [f["text"] for f in facts]
        if ticket["intent"]["service_kind"] == "complaint":
            notes.append("已核对同案订单和来信，投诉仍在核查，责任尚未确认。")
        if not notes:
            notes.append("已核对同案订单，后续处理仍待客服确认。")
        return " ".join(notes), facts


def quality_with_verified_dates(inherited, run, data, reply, accepted):
    result=inherited(run,data,reply,accepted)
    trace=run.metadata.get("relay_pilot")
    if not trace or not reply:
        return result
    dates = {}
    return_orders = {}
    for fact in trace["service_facts"]:
        if fact["key"] not in ("refund", "delivery"):
            continue
        if fact.get("tool") == "return_shipment_status":
            scope = fact["value"]
        else:
            scope = fact["key"]
        for stamp in intelligence.DATE.findall(fact["text"]):
            dates.setdefault(stamp, set()).add(scope)
            if scope in ("carrier_delivered", "carrier_accepted") and fact.get("order_id"):
                return_orders.setdefault((stamp, scope), set()).add(fact["order_id"])
    excluded = []
    uncertain_notification = []
    notification_unverified = any("shipping_notification" in fact.get("unverified", [])
                                  for fact in trace["service_facts"])
    for finding in result["findings"]:
        quote = finding["quote"]
        if (notification_unverified and finding["code"] == "material_commitment" and
                quote.casefold() == "will arrive" and len(re.findall(r"\bwill arrive\b", reply, re.I)) == 1
                and NOTICE_TIMING_UNKNOWN.search(reply)):
            excluded.append(finding)
            uncertain_notification.append(quote)
            continue
        if finding["code"]!="unverified_contact_channel" or quote not in dates:
            continue
        phrases = []
        if "refund" in dates[quote]:
            phrases.append(r"更新(?:时间|日期)?(?:是|为|于)?|updated (?:on|at)")
        if "delivery" in dates[quote]:
            phrases.append(r"(?:发运|出库)物流记录[（(]|outbound scan(?: [(]| from | on |,? dated )")
        stamp = re.escape(quote)
        contexts = [rf"(?:{phrase})\s*{stamp}" for phrase in phrases]
        for state in ("carrier_accepted", "carrier_delivered"):
            if state not in dates[quote]:
                continue
            orders = return_orders.get((quote, state), ())
            cited_orders = {value.upper() for value in relay_service.ORDER_REFERENCE.findall(reply)
                            if not relay_service.RETURN_REFERENCE.fullmatch(value)}
            if cited_orders - set(orders):
                continue
            order_ids = "|".join(re.escape(order) for order in sorted(orders))
            order = rf"(?: for order (?:{order_ids}))?" if order_ids else ""
            if state == "carrier_accepted":
                contexts.extend((rf"carrier accepted (?:the|your) return{order} on\s*{stamp}",
                                 rf"承运方(?:于|在)\s*{stamp}\s*揽收"))
            else:
                contexts.extend((rf"carrier marked (?:the|your) return{order} (?:as )?delivered on\s*{stamp}",
                                 rf"承运方记录显示退件(?:于|在)\s*{stamp}\s*送达"))
        if "warehouse_received" in dates[quote]:
            contexts.extend((rf"warehouse (?:intake on|(?:received|checked in) (?:the|your) return on)\s*{stamp}",
                             rf"仓库收件记录显示[^。！？;；\n]{{0,20}}的退件于\s*{stamp}\s*已登记入库"))
        hits = re.findall("|".join(contexts), reply, re.I) if contexts else []
        if hits and len(hits)==reply.count(quote):
            excluded.append(finding)
    if not excluded:
        return result
    remaining=[item for item in result["findings"] if item not in excluded]
    status="blocked" if any(item["severity"]=="block" for item in remaining) else "review_required"
    return dict(result, findings=remaining, status=status,
                verified_record_dates=[item["quote"] for item in excluded if item["code"]=="unverified_contact_channel"],
                screened_notice_uncertainty=uncertain_notification)


class RelayPilotMail:
    grounded = False
    lifecycle = False
    fidelity = False
    claim_guard = None
    service_planning = False
    complaint_management = False

    def __init__(self, provider, orders, cases, phase, *, sandbox_intake=False):
        self.provider = provider
        self.orders = orders
        self.phase = phase
        self.sandbox_intake = sandbox_intake
        self.cases = {(row["subject"], "\n".join(row["turns"])): row
                      for row in cases if row["channel"] == "email"}

    def status_ui(self):
        report = self.provider.report()
        enabled = (bool(self.cases or self.sandbox_intake) and not report["sealed"]
                   and report["requests"] < report["request_cap"])
        replay = getattr(self.provider, "replay", False)
        scope = "Stage 04A 已保存模型响应" if replay else (
            "Relay Store 模拟客户邮箱" if self.sandbox_intake else "Relay Store 授权开发样本")
        return dict(enabled=enabled, replay=replay, remaining_requests=report["request_cap"]-report["requests"],
                    remaining_cny=report["fee_cap_cny"]-report["peak_accounted_cny"],
                    provider_cap=report["request_cap"],
                    scope=scope,
                    orders=self.orders.order_cards(self.orders) if self.sandbox_intake else [],
                    halted=None if enabled else "本轮付费派发关闭")

    @staticmethod
    def admit_sandbox(subject, body):
        if CONTACT.search(subject) or CONTACT.search(body) or len((subject+body).encode()) > 5500:
            raise PermissionError("Sandbox mail requires short, de-identified fixture input")

    def resolve(self, subject, body, selected=None):
        references = {value.upper() for value in relay_service.ORDER_REFERENCE.findall(subject+"\n"+body)
                      if not relay_service.RETURN_REFERENCE.fullmatch(value)}
        if selected is not None and selected not in self.orders:
            raise PermissionError("Order selection is outside this mailbox")
        if selected:
            references.add(selected)
        if len(references) != 1:
            return None
        return self.orders.get(references.pop())

    def generate_ui(self, subject, body, operation_id, *, order_id=None):
        case = self.cases.get((subject, body))
        if case and order_id is None:
            order = self.orders[case["order_id"]]
            admission = "licensed_frozen"
        elif self.sandbox_intake:
            self.admit_sandbox(subject, body)
            order = self.resolve(subject, body, order_id)
            admission = "staff_attested_sandbox"
        else:
            raise PermissionError("This instance only accepts its authorized casebook")
        email = EmailInput(email_id=f"relay-mail-{operation_id}", subject=subject, body=body)
        return self.generate(email, [body], order, admission, operation_id)

    def followup_allowed(self, parent):
        trace = parent.metadata.get("relay_pilot", {})
        return self.sandbox_intake and trace.get("input_scope") == "staff_attested_sandbox"

    @staticmethod
    def provider_history(parent, context_messages):
        trace = parent.metadata.get("relay_pilot", {})
        allowed = set(trace.get("provider_staff_hashes", ()))
        if (trace.get("reply_run") or {}).get("provider_id") and not trace.get("output_issue"):
            allowed.add(digest(trace["reply"]))
        customers = [m["body"] for m in context_messages if m["role"] == "customer"]
        staff = [m["body"] for m in context_messages
                 if m["role"] == "assistant_simulation" and digest(m["body"]) in allowed]
        return customers, staff

    def validate_followup_ui(self, parent, body, *, context_messages, subject):
        if not self.followup_allowed(parent):
            raise PermissionError("This thread does not allow sandbox follow-ups")
        customers, staff = self.provider_history(parent, context_messages)
        self.admit_sandbox(subject, "\n".join([*customers, *staff, body]))

    def generate_followup_ui(self, parent, body, operation_id, *, context_messages, subject):
        self.validate_followup_ui(parent, body, context_messages=context_messages, subject=subject)
        trace = parent.metadata["relay_pilot"]
        order = self.resolve(subject, body, trace.get("bound_order"))
        history, staff_replies = self.provider_history(parent, context_messages)
        email = EmailInput(email_id=f"relay-mail-{operation_id}", subject=subject,
                           body=assemble_context(context_messages, subject=subject, body=body))
        return self.generate(email, [*history, body], order, "staff_attested_sandbox", operation_id,
                             context_hash=digest(context_messages), staff_replies=staff_replies)

    def generate(self, email, turns, order, admission, operation_id, context_hash=None, *, staff_replies=()):
        subject = email.subject
        self.orders.claim_mail_input(operation_id, dict(
            subject=subject, body=email.body, order=order["id"] if order else None,
            admission=admission, context=context_hash))
        identity = f"mail:p1:{operation_id}"
        integrated = getattr(self, "build", None) == "relay-stage07a"
        strict_transport = not integrated
        trace = read_context(self.provider, identity, email, turns, self.phase, order, None,
                             channel="email", subject=subject, strict=strict_transport, staff_replies=staff_replies,
                             grounded=self.grounded, lifecycle=self.lifecycle,
                             evidence_store=self.orders if self.fidelity else None,
                             service_planning=self.service_planning, complaint_management=self.complaint_management,
                             bound_reads=getattr(self,"bound_reads",False))
        trace.update(input_scope=admission, bound_order=order["id"] if order else None,
                     provider_staff_hashes=[digest(text) for text in staff_replies])
        draft(self.provider, identity, trace, turns, self.phase, "email", subject, strict=strict_transport,
              staff_replies=staff_replies, fidelity=self.fidelity, order=order, claim_guard=self.claim_guard)
        if getattr(self, "preview_guard", None):
            self.preview_guard(trace, turns)
        started = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        interpretation, reply = trace["analysis_run"], trace["reply_run"]
        rid = reply["request_id"] if reply else digest([identity, email.body])
        projection = getattr(self, "staff_summary", None)
        result = make_run(dict(email=email.model_dump(), analysis=dict(data=trace["analysis"],
            call=dict(run_id=interpretation["request_id"] if interpretation else rid)),
            replies={"A_GUIDED": dict(reply=trace["reply"], runtime=dict(facts=[], events=[]), call=dict(
                run_id=rid, raw=json.dumps(dict(reply=trace["reply"]), ensure_ascii=False),
                elapsed_ms=reply["elapsed_ms"] if reply else 0.0,
                metadata=dict(dispatch_at=started, provider_body_deltas=reply["body_deltas"] if reply else 0)))},
            dataset_role="SOURCE_GROUNDED_DEVELOPMENT", annotation_status="AI_PROVISIONAL_NOT_HUMAN_GOLD"),
            staff_summary=projection(trace, turns, subject) if projection else None)
        fact_draft = trace.get("draft_source") == "billing_facts"
        arm = "Relay Store 账单核对草稿" if fact_draft else "Relay Store 候选"
        build = ("relay-stage06a" if self.complaint_management else "relay-stage05a" if self.service_planning else "relay-stage04b-r1" if self.claim_guard else "relay-stage04b" if self.fidelity else "relay-stage04a-r1" if self.lifecycle else
                 "relay-stage04a" if self.grounded else intelligence.BUILD)
        if integrated:
            build = self.build
        config = result.config.model_copy(update=dict(prompt_version=build,
            parameters=dict(result.config.parameters, arm=arm, product_build=build,
                            context_hash=context_hash, product_transport="bounded_deepseek", source="relay_pilot_mail")))
        metadata = dict(result.metadata, relay_pilot=trace)
        if trace.get('draft_source') == 'verified_policy':
            metadata.update(evidence_identity='VERIFIED_REVIEW_PERIODS', reply_run_id=None)
        if trace.get('draft_source') == 'verified_measurement':
            metadata.update(evidence_identity='VERIFIED_GARMENT_MEASUREMENT',reply_run_id=None)
        if trace.get('draft_source') == 'verified_order':
            metadata.update(evidence_identity='VERIFIED_ORDERED_QUANTITY',reply_run_id=None)
        if trace.get('draft_source') == 'verified_price':
            metadata.update(evidence_identity='VERIFIED_OPTION_PRICE', reply_run_id=None)
        if fact_draft:
            metadata.update(evidence_identity="SCOPED_STORE_FACTS_DRAFT", reply_run_id=None)
        return result.model_copy(update=dict(config=config, cohort_id=config.cohort_id,
            idempotency_key=idempotency_key(email, config), metadata=metadata))
