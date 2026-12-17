"""Compiled bounded 10-stage LangGraph StateGraph for DataLens AI."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents.nodes import AgentNodes, build_initial_state
from app.agents.state import AgentState
from app.core.config import Settings
from app.schemas.chat import ChatAnalysisResponse


def build_analyst_graph(nodes: AgentNodes, settings: Settings):
    """Compile the bounded 10-stage analytical StateGraph with conditional routing."""
    graph = StateGraph(AgentState)

    graph.add_node("stage_1_understand_question", nodes.stage_1_understand_question)
    graph.add_node("stage_2_select_datasets", nodes.stage_2_select_datasets)
    graph.add_node("stage_3_plan_analysis", nodes.stage_3_plan_analysis)
    graph.add_node("stage_4_select_tools", nodes.stage_4_select_tools)
    graph.add_node("stage_5_generate_sql", nodes.stage_5_generate_sql)
    graph.add_node("stage_6_validate_execute_sql", nodes.stage_6_validate_and_execute_sql)
    graph.add_node("stage_6b_direct_tool", nodes.stage_6b_execute_direct_tool)
    graph.add_node("stage_7_verify_results", nodes.stage_7_verify_results)
    graph.add_node("stage_8_build_visualization", nodes.stage_8_build_visualization)
    graph.add_node("stage_9_generate_answer", nodes.stage_9_generate_grounded_answer)
    graph.add_node("stage_10_update_context", nodes.stage_10_update_session_context)

    graph.add_edge(START, "stage_1_understand_question")
    graph.add_conditional_edges(
        "stage_1_understand_question",
        lambda s: "fail" if s.get("route_action") == "fail" else "continue",
        {"fail": "stage_9_generate_answer", "continue": "stage_2_select_datasets"},
    )
    graph.add_edge("stage_2_select_datasets", "stage_3_plan_analysis")
    graph.add_edge("stage_3_plan_analysis", "stage_4_select_tools")

    graph.add_conditional_edges(
        "stage_4_select_tools",
        lambda s: "sql" if s.get("route_action") == "sql" else "direct",
        {
            "sql": "stage_5_generate_sql",
            "direct": "stage_6b_direct_tool",
        },
    )

    graph.add_edge("stage_5_generate_sql", "stage_6_validate_execute_sql")
    graph.add_conditional_edges(
        "stage_6_validate_execute_sql",
        lambda s: (
            "retry"
            if s.get("sql_error") and int(s.get("sql_retries") or 0) <= settings.max_sql_retries
            else ("abort" if s.get("sql_error") else "ok")
        ),
        {
            "retry": "stage_5_generate_sql",
            "abort": "stage_9_generate_answer",
            "ok": "stage_7_verify_results",
        },
    )

    graph.add_edge("stage_6b_direct_tool", "stage_7_verify_results")
    graph.add_edge("stage_7_verify_results", "stage_8_build_visualization")
    graph.add_edge("stage_8_build_visualization", "stage_9_generate_answer")
    graph.add_edge("stage_9_generate_answer", "stage_10_update_context")
    graph.add_edge("stage_10_update_context", END)

    return graph.compile()


def run_analyst_workflow(
    *,
    compiled_graph,
    request_id: str,
    session_id: str,
    question: str,
    dataset_ids: list[str] | None = None,
    chart_preference: str | None = None,
    previous_analysis_id: str | None = None,
) -> ChatAnalysisResponse:
    """Execute the compiled LangGraph workflow with bounded recursion limit."""
    initial = build_initial_state(
        request_id=request_id,
        session_id=session_id,
        question=question,
        dataset_ids=dataset_ids,
        chart_preference=chart_preference,
        previous_analysis_id=previous_analysis_id,
    )
    final_state = compiled_graph.invoke(initial, config={"recursion_limit": 20})
    return ChatAnalysisResponse.model_validate(final_state["final_response"])
