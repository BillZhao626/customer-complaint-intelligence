"""Opt-in task-aware customer chat on Relay's existing commands and SQLite timeline."""
import json
import logging

from src.application import relay_intelligence as intelligence
from src.application.p7_m2_chat_policy import explicit_human_request
from src.application.relay_corpus import CONTACT
from src.application.relay_pilot import RelayPilotChat, locale_for
from src.application.relay_task_context import infer_task, uses
from src.application.relay_task_facts import resolve
from src.application.p7_m2_chat import now

LOGGER = logging.getLogger(__name__)
BUILD = "relay-stage02a-task-context-v1"


def render_record_reply(facts, decision, task, current, locale):
    """Small offline renderer for verified facts and the present turn's action boundary."""
    if decision["route"] in ("bind", "human", "confirm"):
        return intelligence.safe_reply(facts, decision, locale)
    if not facts:
        return "这次没有查到能确认的记录。" if locale == "zh" else "I couldn't verify that from the records available."
    clarify = intelligence.clarification_for(facts, decision)
    if clarify == "select_order_line":
        return "请告诉我这次要核对哪件商品。" if locale == "zh" else "Which item would you like me to check?"
    if clarify == "identify_return":
        return "请确认是哪个退货单。" if locale == "zh" else "Which return should I check?"
    parts = [intelligence.customer_fact(f, locale) for f in facts]
    restrictions = " ".join(task["restrictions"])
    kind = task["kind"]
    if locale == "zh":
        if kind == "refund_status" and uses(current, r"(?:卡|账户).{0,8}(?:停用|注销|关闭)"):
            parts[-1] += "原卡停用后款项会入到哪里，商家记录无法确认。"
        if uses(restrictions, r"(?:别|不用|不要).{0,18}(?:改收款|改支付|改退款)"):
            parts.append("这次只查进度，没有更改收款方式。")
        if kind == "inventory" and uses(current, r"网店.{0,12}(?:照常|别动)|别动那单"):
            parts.append("网店订单保持原样。")
        if kind == "complaint_status" and uses(restrictions, r"另开|不方便接电话|回这边|回邮件"):
            parts.append("这里可以回复原事项，不用接电话，也没有另开单。")
        if kind == "component_exchange":
            if uses(current, r"谢谢|帮我.{0,8}扣回"):
                parts.insert(0, "谢谢你说明门店同事已经帮过忙。")
            if uses(current, r"想留|不用处理|好好的|只核"):
                parts.append(f"核对范围是{task['part'] or '这个配件'}，其余商品保持原样。")
            if uses(current, r"也记|之前|上次") and uses(current, r"整单|一起退"):
                parts.append("你说曾被要求一起退，这可以随原问题继续核对。本轮没有新登记。")
    else:
        if kind == "return_method" and uses(restrictions, r"change.*address|address.*change"):
            parts.append("No address was changed.")
        if kind == "delivery" and uses(restrictions, r"replacement|send another"):
            parts.append("No replacement was arranged.")
        if kind == "product" and task["transition"] == "withdraw_and_switch":
            parts.insert(0, "Glad it turned up. No delivery case has been opened.")
        if kind == "inventory" and uses(restrictions, r"keep it|keeping"):
            parts.append("No return was opened for the item you’re keeping.")
    return " ".join(parts)


class TaskAwareRelayChat(RelayPilotChat):
    build = BUILD
    infer = staticmethod(infer_task)
    render_reply = staticmethod(render_record_reply)
    reply_issue = staticmethod(intelligence.stop_reason)
    scoped_writer = False
    grounded = False
    lifecycle = False
    fidelity = False
    claim_guard = None
    service_planning = False
    complaint_management = False

    @staticmethod
    def complete_reply(reply, facts, task, locale, *, route):
        return reply, None

    @staticmethod
    def deliver(facts, decision, reply, locale):
        return reply

    @staticmethod
    def resolve_turn(store, order, task, current, *, plan, scope):
        return resolve(store, order, task, current, plan=plan, material=scope["material"], edited=scope["intent"])

    @staticmethod
    def order_references(current):
        return {ref.upper() for ref in intelligence.ORDER_REFERENCE.findall(current)
                if not intelligence.RETURN_REFERENCE.fullmatch(ref)}

    def last_reply(self, session, scope):
        if not scope.get("last_operation"):
            return None
        with self.connect() as db:
            row = db.execute("SELECT trace FROM chat_turns WHERE session=? AND operation=?",
                             (session, scope["last_operation"])).fetchone()
        if row:
            return json.loads(row["trace"]).get("reply")
        return None

    def run_turn(self, session, operation, object_id, scope):
        turns = scope["texts"]
        current = turns[-1]
        order = self.orders.get(object_id)
        prior = scope.get("task_context") or {}
        task = self.infer(order, current, prior, len(turns))
        references = self.order_references(current)
        conflicting = order and bool(references - {object_id})
        if not task["kind"] and self.provider is None and task["transition"] != "withdraw" and not conflicting:
            return super().run_turn(session, operation, object_id, scope)
        identity = f"customer:{session}:{operation}"
        trace = dict(operation=operation, object=object_id, start=now(), live=self.provider is not None, build=self.build)
        plan = None
        try:
            if not self.stage(session, operation, object_id, "analyzing", "正在查看这次的问题…"):
                return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            if conflicting:
                task.pop("other_tasks", None)
                task.update(kind=None, line_id=None, return_id=None, transition="unbind_requested")
                facts = []
                decision = dict(route="bind", bound_order=None, intent=None)
            else:
                # Only carry the customer turns needed for literal-evidence validation.
                selected = [item["quote"] for item in task["evidence"]]
                # Previous replies can resolve references, but must never be read as store facts.
                need_previous = len(selected) > 1 or (self.complaint_management == 'relay-v4' and len(turns) > 1)
                previous = self.last_reply(session, scope) if need_previous else None
                if self.provider:
                    context = {"current_binding": task}
                    if len(selected) > 1:
                        context["prior_task"] = {k: v for k, v in prior.items() if k != "evidence"}
                    if previous and not CONTACT.search(previous):
                        context["previous_displayed_reply"] = previous if self.build == "relay-stage07a" else previous[:2400]
                    try:
                        analysis_turns = turns if self.grounded else selected
                        plan, receipt = intelligence.analyze(self.provider, identity, analysis_turns, self.phase,
                                                              order=order, task_context=context, grounded=self.grounded,
                                                              lifecycle=self.lifecycle, service_planning=self.service_planning,
                                                              complaint_management=self.complaint_management,
                                                              previous_analysis=scope.get("analysis"))
                        trace.update(analysis_run=receipt, analysis_id=receipt["request_id"],
                                     plan=plan.model_dump(), analysis=intelligence.projection(plan, order))
                        if self.grounded:
                            trace["analysis"]["complaint_relations"] = intelligence.complaint_relations(plan, analysis_turns)
                    except intelligence.InterpretationRejected as error:
                        trace.update(analysis_issue="interpretation_rejected", analysis_run=error.response)
                    except Exception as error:
                        trace["analysis_issue"] = type(error).__name__
                    task = self.infer(order, current, prior, len(turns), plan)
                    if hasattr(plan, "_records"):
                        from src.application.relay_concerns import reconcile_continuation
                        reconcile_continuation(plan, task)
                        trace["analysis"] = intelligence.projection(plan, order)
                        trace["analysis"]["complaint_relations"] = intelligence.complaint_relations(plan, turns)
                facts, decision = self.resolve_turn(self.retail, order, task, current, plan=plan, scope=scope)
                if hasattr(plan, "_records"):
                    from src.application.relay_concerns import resolve as read_concerns
                    facts, decision = read_concerns(plan, order, facts, decision, "chat", self.retail,
                                                    getattr(self,"bound_reads",False))
                    trace["need_links"] = plan._dispositions
            if explicit_human_request(current) and not conflicting:
                decision.update(route="human", intent=None)
            trace.update(task_context=task, service_facts=facts, decision=decision)
            for fact in facts:
                if not self.publish_fact(session, operation, object_id, fact):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
            locale = locale_for([current])
            fallback = self.render_reply(facts, decision, task, current, locale)
            if task["transition"] == "withdraw":
                fallback = ("这轮先停下原事项，没有新增登记。" if locale == "zh"
                            else "I’ll leave the previous issue there. No new case was opened.")
            reply = fallback
            only_control = getattr(self, 'only_control', None)
            prepare = getattr(self, 'planned_reply', None)
            planned = (prepare(trace, turns, locale, 'chat', order, self.reply_issue)
                       if prepare and not conflicting and not trace.get("analysis_issue") else None)
            if planned:
                reply = planned
            elif only_control and only_control(facts, decision):
                reply = ""
                trace["control_only"] = True
            elif self.provider and not conflicting and not trace.get("analysis_issue"):
                if not self.stage(session, operation, object_id, "generating", "正在整理答复…"):
                    return self.finish_turn(session, operation, object_id, scope, trace, suppress=True)
                options = dict(route=decision, locale=locale, channel="chat", plan=trace.get("plan"),
                               task_context=task, scoped_writer=self.scoped_writer, fidelity=self.fidelity,
                               claim_contract=self.claim_guard is not None)
                try:
                    outcome = intelligence.compose(self.provider, identity, [current], facts, self.phase, **options)
                    first = outcome["raw"].strip()
                    if self.fidelity:
                        from src.application.relay_response_fidelity import adjudicate, inspect

                        checker = self.claim_guard or adjudicate
                        verdict = checker(first, turns, facts, decision, "chat", locale, order, self.reply_issue)
                        trace["fidelity"] = verdict.trace()
                        first, issue = verdict.text, verdict.issue
                    else:
                        issue = self.reply_issue(first, selected, facts, route=decision)
                    trace["reply_run"] = outcome
                    if issue in intelligence.REWRITE_GUIDANCE:
                        trace.update(first_reply_run=outcome, first_output_issue=issue)
                        outcome = intelligence.compose(self.provider, identity, [current], facts, self.phase,
                                                       rewrite=issue, **options)
                        trace["reply_run"] = outcome
                        first = outcome["raw"].strip()
                        if self.fidelity:
                            verdict = checker(first, turns, facts, decision, "chat", locale, order, self.reply_issue)
                            trace["fidelity_after_rewrite"] = verdict.trace()
                            first, issue = verdict.text, verdict.issue
                        else:
                            issue = self.reply_issue(first, selected, facts, route=decision)
                    trace["output_issue"] = issue
                    if not issue:
                        completed, adjustment = self.complete_reply(first, facts, task, locale, route=decision)
                        adjusted_issue = None
                        if adjustment and self.claim_guard:
                            from src.application.relay_claim_verification import inspect as inspect_claims

                            adjusted_issue = inspect_claims(completed, turns, facts, decision, "chat", order, self.reply_issue)[2]
                        elif adjustment:
                            adjusted_issue = (inspect(completed, turns, facts, decision, "chat", order, self.reply_issue)[0]
                                              if self.fidelity else self.reply_issue(completed, selected, facts, route=decision))
                        if adjustment and not adjusted_issue:
                            trace["draft_adjustment"] = adjustment
                            reply = completed
                        else:
                            reply = first
                except Exception as error:
                    trace["output_issue"] = type(error).__name__
            elif self.provider:
                trace["output_issue"] = trace.get("analysis_issue") or "object_conflict"
            source = (trace['draft_source'] if planned else "verified_control" if trace.get("control_only")
                      else "model" if reply != fallback else "task_record_reply")
            reply = self.deliver(facts, decision, reply, locale)
            trace.update(reply=reply, draft_source=source,
                         service_result=decision["route"] if decision["route"] != "direct" else "answered")
        except Exception as error:
            LOGGER.warning("Task-aware turn unavailable (%s)", type(error).__name__)
            trace.update(error=type(error).__name__, reply=intelligence.safe_reply(
                trace.get("service_facts", []), trace.get("decision", {"route": "general"}), locale_for([current])))
        self.finish_turn(session, operation, object_id, scope, trace)
