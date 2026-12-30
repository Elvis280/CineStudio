"""FastAPI endpoints for architecture artifacts and repository knowledge graphs."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request, status

from backend.architecture.architecture_service import ArchitectureService
from backend.architecture.provider import (
    ArchitectureProviderError,
    ArchitectureRateLimitError,
    ArchitectureResponseError,
)
from backend.graph.builder import KnowledgeGraphBuilder
from backend.graph.queries import (
    get_component_detail,
    get_component_subgraph,
    list_components,
)
from backend.graph.serializer import paginate_graph
from backend.models.architecture import (
    ArchitectureArtifact,
    FetchArchitectureRequest,
    ManualArchitectureImportRequest,
)
from backend.models.knowledge_graph import (
    ComponentDetailResponse,
    GraphNode,
    KnowledgeGraph,
    PaginatedGraphResponse,
)
from backend.storage.database import RepositoryDatabase

router = APIRouter(prefix="/api/repositories", tags=["architecture-and-graph"])


def _get_arch_service(request: Request) -> ArchitectureService:
    return request.app.state.architecture_service


def _get_db(request: Request) -> RepositoryDatabase:
    return request.app.state.database


def _get_graph_builder(request: Request) -> KnowledgeGraphBuilder:
    return request.app.state.graph_builder


@router.post(
    "/{owner}/{repo}/architecture",
    response_model=ArchitectureArtifact,
    summary="Fetch and persist an architecture artifact from GitDiagram",
)
async def fetch_architecture(
    owner: str,
    repo: str,
    request: Request,
    payload: FetchArchitectureRequest | None = None,
) -> ArchitectureArtifact:
    service = _get_arch_service(request)
    body = payload or FetchArchitectureRequest()
    try:
        return await service.fetch_and_store(
            owner,
            repo,
            provider_override=body.provider,
            force_refresh=body.force_refresh,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ArchitectureRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="GitDiagram is rate limiting requests. Please wait before retrying.",
            headers={"Retry-After": "60"},
        ) from exc
    except ArchitectureResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitDiagram returned an invalid response. Check the saved diagram and try again.",
        ) from exc
    except ArchitectureProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitDiagram is temporarily unavailable. Retry shortly.",
        ) from exc


@router.get(
    "/{owner}/{repo}/architecture",
    response_model=ArchitectureArtifact,
    summary="Get the latest persisted architecture artifact for a repository",
)
async def get_architecture(owner: str, repo: str, request: Request) -> ArchitectureArtifact:
    service = _get_arch_service(request)
    artifact = service.get_architecture(owner, repo)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No architecture artifact stored for '{owner}/{repo}'.",
        )
    return artifact


@router.post(
    "/{owner}/{repo}/architecture/import",
    response_model=ArchitectureArtifact,
    summary="Manually import Mermaid source and/or structured architecture metadata",
)
async def import_architecture(
    owner: str,
    repo: str,
    payload: ManualArchitectureImportRequest,
    request: Request,
) -> ArchitectureArtifact:
    service = _get_arch_service(request)
    try:
        return service.import_manual(owner, repo, payload)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/{owner}/{repo}/graph",
    response_model=PaginatedGraphResponse,
    summary="Build and persist the repository knowledge graph",
)
async def build_knowledge_graph(
    owner: str,
    repo: str,
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
) -> PaginatedGraphResponse:
    db = _get_db(request)
    profile = db.get_latest_profile(owner, repo)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{owner}/{repo}' must be indexed before building its knowledge graph.",
        )

    architecture = db.get_latest_architecture(owner, repo, profile.commit_sha)
    builder = _get_graph_builder(request)
    kg = builder.build(profile, architecture)
    db.save_knowledge_graph(kg)
    return paginate_graph(kg, offset=offset, limit=limit)


@router.get(
    "/{owner}/{repo}/graph",
    response_model=PaginatedGraphResponse,
    summary="Retrieve a paginated view of the repository knowledge graph",
)
async def get_knowledge_graph(
    owner: str,
    repo: str,
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
) -> PaginatedGraphResponse:
    db = _get_db(request)
    kg = db.get_latest_knowledge_graph(owner, repo)
    if kg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No knowledge graph built for '{owner}/{repo}'. POST /graph first.",
        )
    return paginate_graph(kg, offset=offset, limit=limit)


@router.get(
    "/{owner}/{repo}/components",
    response_model=list[GraphNode],
    summary="List architecture component nodes in the repository knowledge graph",
)
async def get_components(owner: str, repo: str, request: Request) -> list[GraphNode]:
    db = _get_db(request)
    kg = db.get_latest_knowledge_graph(owner, repo)
    if kg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No knowledge graph built for '{owner}/{repo}'. POST /graph first.",
        )
    return list_components(kg)


@router.get(
    "/{owner}/{repo}/components/{component_id}",
    response_model=ComponentDetailResponse,
    summary="Get details and source file links for a specific architecture component",
)
async def get_component(
    owner: str, repo: str, component_id: str, request: Request
) -> ComponentDetailResponse:
    db = _get_db(request)
    kg = db.get_latest_knowledge_graph(owner, repo)
    if kg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No knowledge graph built for '{owner}/{repo}'. POST /graph first.",
        )
    detail = get_component_detail(kg, component_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component '{component_id}' not found in knowledge graph for '{owner}/{repo}'.",
        )
    return detail


@router.get(
    "/{owner}/{repo}/components/{component_id}/graph",
    response_model=KnowledgeGraph,
    summary="Get a bounded subgraph centered on a specific architecture component",
)
async def get_component_graph(
    owner: str,
    repo: str,
    component_id: str,
    request: Request,
    depth: int = Query(default=2, ge=1, le=5),
    max_nodes: int = Query(default=200, ge=1, le=1000),
) -> KnowledgeGraph:
    db = _get_db(request)
    kg = db.get_latest_knowledge_graph(owner, repo)
    if kg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No knowledge graph built for '{owner}/{repo}'. POST /graph first.",
        )
    settings = request.app.state.settings
    bounded_depth = min(depth, settings.max_subgraph_depth)
    subgraph = get_component_subgraph(kg, component_id, depth=bounded_depth, max_nodes=max_nodes)
    if subgraph is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component '{component_id}' not found in knowledge graph for '{owner}/{repo}'.",
        )
    return subgraph
