"""Інваріанти Movie (каталог) і Profile (профіль)."""
import uuid

import pytest
from catalog_service.domain.movie import InvalidMovie, Movie
from catalog_service.generated.models import AccessTier, AgeRating, Genre
from profile_service.domain.profile import InvalidProfile, Profile
from profile_service.generated.models import Language


def movie(**overrides) -> Movie:
    details = {"title": "Alien", "description": "In space no one can hear you scream.", "release_year": 1979,
               "genres": [Genre.SCI_FI, Genre.HORROR], "duration_minutes": 117, "age_rating": AgeRating.R,
               "access_tier": AccessTier.BASIC}
    return Movie.publish(**{**details, **overrides})


def test_movie_primary_genre_is_first():
    assert movie().primary_genre == Genre.SCI_FI


@pytest.mark.parametrize("overrides", [
    {"title": "   "},
    {"genres": []},
    {"genres": [Genre.DRAMA, Genre.DRAMA]},
    {"genres": [Genre.DRAMA, Genre.WAR, Genre.HISTORY, Genre.ACTION]},
])
def test_movie_invariants(overrides):
    with pytest.raises(InvalidMovie):
        movie(**overrides)


def test_movie_revise_checks_invariants():
    m = movie()
    with pytest.raises(InvalidMovie):
        m.revise(genres=[])
    m.revise(title="Aliens", release_year=1986)
    assert (m.title, m.release_year) == ("Aliens", 1986)


def profile(**overrides) -> Profile:
    args = {"user_id": uuid.uuid4(), "email": "a@example.com", "display_name": "  Ann ",
            "favorite_genres": ["drama"], "language": Language.EN}
    return Profile.create(**{**args, **overrides})


def test_profile_name_is_trimmed():
    assert profile().display_name == "Ann"


@pytest.mark.parametrize("overrides", [
    {"display_name": "  "},
    {"favorite_genres": ["drama", "drama"]},
    {"favorite_genres": ["drama", "war", "history", "action", "comedy", "crime"]},
])
def test_profile_invariants(overrides):
    with pytest.raises(InvalidProfile):
        profile(**overrides)


def test_profile_change_reports_real_changes_only():
    p = profile()
    assert p.change(display_name=" Ann ") is False  # після обрізання те саме ім'я
    assert p.change(favorite_genres=["comedy"]) is True and p.favorite_genres == ["comedy"]
