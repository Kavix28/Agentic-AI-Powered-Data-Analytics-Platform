"""Session-scoped conversational analytics, history, and analysis run retrieval endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from starlette.concurrency import run_in_threadpool

from app.agents.graph import build_analyst_graph, run_analyst_workflow
from app.agents.nodes import AgentNodes
from app.api.deps import (
    get_app_settings,
    get_conversation_repo,
    get_dataset_repo,
    get_llm_provider,
    get_relationship_repo,
    get_tool_registry,
    verify_session_access,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.providers.base import BaseLLMProvider
from app.repositories.conversation_repo import ConversationRepository
from app.repositories.dataset_repo import DatasetRepository
from app.repositories.relationship_repo import RelationshipRepository
from app.repositories.session_repo import SessionRecord
from app.schemas.chat import ChatAnalysisResponse, ChatRequest, MessageListResponse
from app.tools.registry import AnalyticalToolRegistry

router = APIRouter(prefix="/sessions/{session_id}", tags=["chat"])


@router.post(
    "/chat",
    response_model=ChatAnalysisResponse,
    summary="Ask a natural language analytical question over active session datasets",
)
async def chat_with_data(
    request: Request,
    payload: ChatRequest,
    session: SessionRecord = Depends(verify_session_access),
    settings: Settings = Depends(get_app_settings),
    llm_provider: BaseLLMProvider = Depends(get_llm_provider),
    tools: AnalyticalToolRegistry = Depends(get_tool_registry),
    dataset_repo: DatasetRepository = Depends(get_dataset_repo),
    relationship_repo: RelationshipRepository = Depends(get_relationship_repo),
    conversation_repo: ConversationRepository = Depends(get_conversation_repo),
) -> ChatAnalysisResponse:
    nodes = AgentNodes(
        settings=settings,
        llm_provider=llm_provider,
        tools=tools,
        dataset_repo=dataset_repo,
        relationship_repo=relationship_repo,
        conversation_repo=conversation_repo,
    )
    compiled_graph = build_analyst_graph(nodes, settings)
    req_id = getattr(request.state, "request_id", "req_unknown")

    return await run_in_threadpool(
        run_analyst_workflow,
        compiled_graph=compiled_graph,
        request_id=req_id,
        session_id=session.id,
        question=payload.question,
        dataset_ids=payload.dataset_ids,
        chart_preference=payload.chart_preference,
        previous_analysis_id=payload.previous_analysis_id,
    )


@router.get(
    "/messages",
    response_model=MessageListResponse,
    summary="Retrieve paginated conversation history for the active session",
)
def list_messages(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: SessionRecord = Depends(verify_session_access),
    conversation_repo: ConversationRepository = Depends(get_conversation_repo),
) -> MessageListResponse:
    items, total = conversation_repo.list_messages(session.id, limit=limit, offset=offset)
    return MessageListResponse(messages=items, total=total, limit=limit, offset=offset)


@router.get(
    "/analysis/{analysis_id}",
    response_model=ChatAnalysisResponse,
    summary="Retrieve a specific analysis run and its execution metadata",
)
def get_analysis_run(
    analysis_id: str,
    session: SessionRecord = Depends(verify_session_access),
    conversation_repo: ConversationRepository = Depends(get_conversation_repo),
) -> ChatAnalysisResponse:
    run = conversation_repo.get_analysis_run(session.id, analysis_id)
    if run is None or run.response is None:
        raise AppError(
            status_code=404,
            code="ANALYSIS_NOT_FOUND",
            message=f"Analysis '{analysis_id}' was not found in this session.",
        )
    return run.response
