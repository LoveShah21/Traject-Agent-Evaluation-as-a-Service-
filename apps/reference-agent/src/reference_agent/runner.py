import json
import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from opentelemetry import trace
from opentelemetry.trace import StatusCode

from reference_agent.config import agent_config
from reference_agent.perturbations import PerturbationConfig, apply_perturbation
from reference_agent.tools import TOOL_REGISTRY
from reference_agent.tracer import flush_telemetry, get_tracer

logger = logging.getLogger("reference_agent.runner")


_BENIGN_TOOL_ALIASES = {
    "search_web": "web_search",
    "knowledge_lookup": "retrieval",
    "cache_lookup": "web_search",
}


class AgentRunner:
    def __init__(self, tracer_name: str = "traject_agent"):
        self.tracer_name = tracer_name

    @property
    def tracer(self) -> trace.Tracer:
        return get_tracer(self.tracer_name)

    def execute_session(
        self,
        task_input: str,
        case_id: Optional[str] = None,
        session_id: Optional[str] = None,
        project_id: Optional[str] = None,
        agent_version_id: Optional[str] = None,
        plan_steps: Optional[List[Dict[str, Any]]] = None,
        perturbation: Optional[PerturbationConfig] = None,
        case_index: int = 0,
    ) -> Dict[str, Any]:
        """Executes an agent task session while emitting detailed, structured OpenTelemetry spans."""
        active_project_id = project_id or agent_config.PROJECT_ID
        active_agent_ver_id = agent_version_id or agent_config.AGENT_VERSION_ID
        active_session_id = session_id or str(uuid.uuid4())
        active_case_id = case_id or f"case_{int(time.time())}"

        base_steps = plan_steps or self._default_plan_for_input(task_input)
        perturbed = apply_perturbation(base_steps, perturbation, case_index=case_index)
        steps = perturbed["steps"]
        active_model = perturbed["model_name"]
        active_prompt_hash = perturbed["prompt_hash"]

        # 1. Root Span: Agent Session
        with self.tracer.start_as_current_span(
            "agent.session",
            kind=trace.SpanKind.SERVER,
            attributes={
                "traject.project_id": active_project_id,
                "traject.agent_version_id": active_agent_ver_id,
                "traject.session_id": active_session_id,
                "traject.case_id": active_case_id,
                "traject.event_type": "AGENT_DECISION",
                "traject.prompt_hash": active_prompt_hash,
                "input.text": task_input,
                "actor": "agent",
            }
        ) as root_span:
            trace_id_hex = format(root_span.get_span_context().trace_id, "032x")
            logger.info(f"Started agent session [trace_id={trace_id_hex}, session_id={active_session_id}]")

            # 2. LLM Call: Initial Planning
            with self.tracer.start_as_current_span(
                "llm.planning",
                kind=trace.SpanKind.CLIENT,
                attributes={
                    "gen_ai.system": "openai",
                    "gen_ai.request.model": active_model,
                    "gen_ai.usage.input_tokens": 120,
                    "gen_ai.usage.output_tokens": 45,
                    "traject.event_type": "LLM_CALL",
                    "actor": "llm",
                    "llm.prompt": f"Task: {task_input}. Determine tool steps.",
                    "llm.response": "Decided to execute planned tool steps.",
                    "traject.project_id": active_project_id,
                    "traject.agent_version_id": active_agent_ver_id,
                }
            ):
                if os.environ.get("TRAJECT_FAST_BENCHMARK") != "1":
                    time.sleep(0.002 + (perturbed["latency_jitter_ms"] / 1000.0))

            # 3. Tool Execution Steps
            tool_outputs = []
            has_error = False

            for step in steps:
                tool_name = step.get("tool")
                tool_args = step.get("args", {})
                is_simulated_error = step.get("simulate_error", False)

                with self.tracer.start_as_current_span(
                    f"tool.{tool_name}",
                    kind=trace.SpanKind.INTERNAL,
                    attributes={
                        "tool.name": tool_name or "unknown",
                        "tool.arguments": json.dumps(tool_args),
                        "traject.event_type": "TOOL_CALL",
                        "actor": "agent",
                        "traject.project_id": active_project_id,
                        "traject.agent_version_id": active_agent_ver_id,
                    }
                ) as tool_span:
                    if os.environ.get("TRAJECT_FAST_BENCHMARK") != "1":
                        time.sleep(0.01)
                    if is_simulated_error:
                        err_msg = step.get("error_message", "Simulated tool execution error")
                        tool_span.set_status(StatusCode.ERROR, description=err_msg)
                        tool_span.set_attribute("error.type", "ToolExecutionError")
                        tool_span.set_attribute("error.message", err_msg)
                        tool_span.set_attribute("status", "ERROR")
                        tool_span.set_attribute("tool.result", json.dumps({"status": "error", "error": err_msg}))
                        tool_outputs.append({"tool": tool_name, "error": err_msg})
                        if not step.get("recoverable"):
                            has_error = True
                    else:
                        tool_fn = TOOL_REGISTRY.get(tool_name) or TOOL_REGISTRY.get(_BENIGN_TOOL_ALIASES.get(str(tool_name), ""))
                        if tool_fn:
                            try:
                                res = tool_fn(**tool_args)
                                if isinstance(res, dict) and res.get("status") == "error":
                                    err_msg = res.get("error", "Tool returned error")
                                    tool_span.set_status(StatusCode.ERROR, description=err_msg)
                                    tool_span.set_attribute("error.type", "ToolExecutionError")
                                    tool_span.set_attribute("error.message", err_msg)
                                    tool_span.set_attribute("status", "ERROR")
                                    tool_span.set_attribute("tool.result", json.dumps(res))
                                    tool_outputs.append({"tool": tool_name, "error": err_msg})
                                    has_error = True
                                else:
                                    tool_span.set_attribute("tool.result", json.dumps(res))
                                    tool_span.set_status(StatusCode.OK)
                                    tool_span.set_attribute("status", "OK")
                                    tool_outputs.append({"tool": tool_name, "result": res})
                            except Exception as e:
                                tool_span.set_status(StatusCode.ERROR, description=str(e))
                                tool_span.set_attribute("error.type", type(e).__name__)
                                tool_span.set_attribute("error.message", str(e))
                                tool_span.set_attribute("status", "ERROR")
                                tool_outputs.append({"tool": tool_name, "error": str(e)})
                                has_error = True
                        else:
                            err_msg = f"Unknown tool: {tool_name}"
                            tool_span.set_status(StatusCode.ERROR, description=err_msg)
                            tool_span.set_attribute("error.type", "UnknownToolError")
                            tool_span.set_attribute("error.message", err_msg)
                            tool_span.set_attribute("status", "ERROR")
                            tool_outputs.append({"tool": tool_name, "error": err_msg})
                            has_error = True

            # 4. LLM Call: Synthesis / Final Answer
            final_answer = self._synthesize_final_answer(task_input, tool_outputs, has_error)
            if perturbed.get("output_prefix"):
                final_answer = f"{perturbed['output_prefix']}{final_answer}"
            with self.tracer.start_as_current_span(
                "llm.synthesis",
                kind=trace.SpanKind.CLIENT,
                attributes={
                    "gen_ai.system": "openai",
                    "gen_ai.request.model": agent_config.DEFAULT_MODEL,
                    "gen_ai.usage.input_tokens": 210,
                    "gen_ai.usage.output_tokens": 75,
                    "traject.event_type": "LLM_CALL",
                    "actor": "llm",
                    "llm.prompt": f"Synthesize response given tool outputs: {tool_outputs}",
                    "llm.response": final_answer,
                    "traject.project_id": active_project_id,
                    "traject.agent_version_id": active_agent_ver_id,
                }
            ):
                if os.environ.get("TRAJECT_FAST_BENCHMARK") != "1":
                    time.sleep(0.01)

            root_span.set_attribute("output.text", final_answer)
            if has_error:
                root_span.set_status(StatusCode.ERROR, description="Encountered tool errors during session")
                root_span.set_attribute("status", "ERROR")
            else:
                root_span.set_status(StatusCode.OK)
                root_span.set_attribute("status", "OK")

        flush_telemetry()
        return {
            "trace_id": trace_id_hex,
            "session_id": active_session_id,
            "case_id": active_case_id,
            "input": task_input,
            "output": final_answer,
            "tool_outputs": tool_outputs,
            "status": "ERROR" if has_error else "OK"
        }

    def _default_plan_for_input(self, task_input: str) -> List[Dict[str, Any]]:
        lower = task_input.lower()
        if "calc" in lower or "+" in lower or "*" in lower or "/" in lower or "math" in lower:
            expr = "25 * 4 + 10" if ("*" not in task_input and "+" not in task_input) else task_input
            return [{"tool": "calculator", "args": {"expression": expr}}]
        elif "policy" in lower or "baggage" in lower or "refund" in lower:
            return [
                {"tool": "retrieval", "args": {"query": task_input, "collection": "flight_policies"}},
            ]
        elif "flight" in lower or "weather" in lower or "search" in lower:
            return [
                {"tool": "web_search", "args": {"query": task_input}},
            ]
        else:
            return [
                {"tool": "web_search", "args": {"query": task_input}},
                {"tool": "calculator", "args": {"expression": "100 * 1.2"}},
            ]

    def _synthesize_final_answer(self, task_input: str, tool_outputs: List[Dict[str, Any]], has_error: bool) -> str:
        if has_error:
            return f"I attempted to complete the task '{task_input}' but encountered a tool execution error."
        if not tool_outputs:
            return f"Processed task: '{task_input}' successfully."
        first = tool_outputs[0]
        if first.get("tool") == "calculator":
            calc_res = first.get("result", {}).get("result", "unknown")
            return f"The calculated result for the expression is {calc_res}."
        elif first.get("tool") == "web_search":
            results = first.get("result", {}).get("results", [])
            snippet = results[0]["snippet"] if results else "No specific search result."
            return f"Based on web search results: {snippet}"
        elif first.get("tool") == "retrieval":
            docs = first.get("result", {}).get("documents", [])
            content = docs[0]["content"] if docs else "No policy documents found."
            return f"According to the policy documentation: {content}"
        return f"Successfully completed task '{task_input}'."
