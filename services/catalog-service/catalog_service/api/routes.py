"""REST API каталогу за contracts/openapi/catalog.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends, Query, Response

from ..application import movies
from ..domain.movie import Movie as MovieAggregate
from ..generated.models import AccessTier, Genre, GenreCount, GenreList, Movie, MovieInput, MoviePage

router = APIRouter(prefix="/api/catalog")
CatalogWriter = Annotated[Principal, Depends(require_scopes("catalog.write"))]


def _dto(movie: MovieAggregate) -> Movie:
    return Movie.model_validate(movie, from_attributes=True)


@router.get("/movies", tags=["movies"], operation_id="listMovies", summary="Search the catalog")
async def list_movies(
    genre: Genre | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    tier: AccessTier | None = None,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> MoviePage:
    items, total = await movies.search_movies(genre, q, tier, page, size)
    return MoviePage(items=[_dto(m) for m in items], page=page, size=size, total=total)


@router.post("/movies", status_code=201, tags=["movies"], operation_id="createMovie",
             summary="Add a movie to the catalog (admin)")
async def create_movie(body: MovieInput, response: Response, _: CatalogWriter) -> Movie:
    movie = await movies.publish_movie(body)
    response.headers["Location"] = f"/api/catalog/movies/{movie.movie_id}"
    return _dto(movie)


@router.get("/movies/{movie_id}", tags=["movies"], operation_id="getMovie", summary="Get a movie")
async def get_movie(movie_id: uuid.UUID) -> Movie:
    return _dto(await movies.get_movie(movie_id))


@router.put("/movies/{movie_id}", tags=["movies"], operation_id="updateMovie",
            summary="Replace movie data (admin)")
async def update_movie(movie_id: uuid.UUID, body: MovieInput, _: CatalogWriter) -> Movie:
    return _dto(await movies.revise_movie(movie_id, body))


@router.get("/genres", tags=["genres"], operation_id="listGenres", summary="Genres with movie counts")
async def list_genres() -> GenreList:
    return GenreList(items=[GenreCount(genre=g, movie_count=n) for g, n in await movies.genre_counts()])
