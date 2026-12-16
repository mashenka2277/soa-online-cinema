"""REST API переглядів за contracts/openapi/viewing.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends, Response

from ..application import viewing
from ..domain.viewing import ViewingSession as SessionAggregate
from ..generated.models import History, HistoryItem, ProgressUpdate, Rating, RatingInput, SessionStart, ViewingSession

router = APIRouter(prefix="/api/viewing")
Reader = Annotated[Principal, Depends(require_scopes("viewing.read"))]
Writer = Annotated[Principal, Depends(require_scopes("viewing.write"))]


def _dto(s: SessionAggregate) -> ViewingSession:
    return ViewingSession(session_id=s.session_id, movie_id=s.movie_id, progress=s.progress, status=s.status,
                          playback_url=viewing.playback_url(s), started_at=s.started_at, updated_at=s.updated_at)


@router.post("/sessions", status_code=201, tags=["sessions"], operation_id="startSession",
             summary="Start watching a movie")
async def start_session(body: SessionStart, response: Response, owner: Writer) -> ViewingSession:
    session = await viewing.start_session(uuid.UUID(owner.user_id), body.movie_id)
    response.headers["Location"] = f"/api/viewing/sessions/{session.session_id}"
    return _dto(session)


@router.patch("/sessions/{session_id}", tags=["sessions"], operation_id="updateSessionProgress",
              summary="Report playback progress")
async def update_session_progress(session_id: uuid.UUID, body: ProgressUpdate, owner: Writer) -> ViewingSession:
    return _dto(await viewing.report_progress(uuid.UUID(owner.user_id), session_id, body.progress))


@router.put("/ratings/{movie_id}", tags=["ratings"], operation_id="rateMovie",
            summary="Rate a movie (repeated rating replaces the previous one)")
async def rate_movie(movie_id: uuid.UUID, body: RatingInput, owner: Writer) -> Rating:
    r = await viewing.rate(uuid.UUID(owner.user_id), movie_id, body.stars)
    return Rating(movie_id=r.movie_id, stars=r.stars, rated_at=r.rated_at)


@router.get("/history/me", tags=["history"], operation_id="getMyHistory",
            summary="Movies the user watched or rated, most recent first")
async def get_my_history(owner: Reader) -> History:
    return History(items=[HistoryItem(**item) for item in await viewing.history(uuid.UUID(owner.user_id))])
