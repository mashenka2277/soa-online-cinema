"""Рекомендації: GenreAffinity, скоринг, різноманітність, правила плану, пояснення."""
import uuid

import pytest
from recommendation_service.domain.recommendation import Movie, RecommendationList
from recommendation_service.domain.taste import UserTasteProfile
from recommendation_service.generated.models import Strategy


def m(title, genres, tier="basic"):
    return Movie(uuid.uuid5(uuid.NAMESPACE_DNS, title), title, genres, tier)


ALIEN = m("Alien", ["sci-fi", "horror"])
STAR_WARS = m("Star Wars", ["sci-fi", "adventure"])
DUNE = m("Dune", ["sci-fi", "adventure"], "premium")
NOTEBOOK = m("The Notebook", ["romance", "drama"])
UP = m("Up", ["animation", "family"], "standard")
MOVIES = [ALIEN, STAR_WARS, DUNE, NOTEBOOK, UP]


def taste(favorites=(), ratings=None, watched=()):
    return UserTasteProfile(uuid.uuid4(), list(favorites), ratings or {}, set(watched))


def build(t, movies=MOVIES, popularity=None, plan=None):
    return RecommendationList.build(t, movies, popularity or {}, plan)


def test_affinity_from_favorites_ratings_and_views():
    t = taste(["sci-fi"], {NOTEBOOK.movie_id: 1, STAR_WARS.movie_id: 5}, [ALIEN.movie_id])
    affinity = t.genre_affinity({x.movie_id: x.genres for x in MOVIES})
    # sci-fi: 1 (профіль) + 0.25 (перегляд) + 1 (5★) = 2.25 - максимум
    assert affinity["sci-fi"] == 1.0
    assert affinity["adventure"] == pytest.approx(1 / 2.25)
    assert affinity["horror"] == pytest.approx(0.25 / 2.25)
    assert "romance" not in affinity and "drama" not in affinity  # 1★ послаблює до від'ємного


def test_cold_start_uses_profile_genres():
    rl = build(taste(["animation"]))
    assert rl.strategy == Strategy.COLD_START
    assert rl.items[0].title == "Up" and rl.items[0].reason == "Matches your favourite genre: Animation"


def test_personalized_excludes_seen_and_explains_by_rating():
    t = taste(["drama"], {STAR_WARS.movie_id: 4}, [NOTEBOOK.movie_id])
    rl = build(t, plan="premium")
    titles = [i.title for i in rl.items]
    assert rl.strategy == Strategy.PERSONALIZED
    assert "Star Wars" not in titles and "The Notebook" not in titles
    dune = next(i for i in rl.items if i.title == "Dune")
    # drama 1.25 - максимум, sci-fi і adventure по 0.5/1.25: жанри 0.5*0.4 = 0.2 < схожість 0.3*1
    assert dune.reason == "Because you rated Star Wars 4★"


def test_score_formula():
    t = taste([], {STAR_WARS.movie_id: 5})
    popularity = {DUNE.movie_id: 2, UP.movie_id: 4}
    dune = next(i for i in build(t, popularity=popularity).items if i.title == "Dune")
    # affinity: sci-fi 1, adventure 1 -> 1.0; similarity 1.0; popularity 2/4
    assert dune.score == pytest.approx(0.5 * 1 + 0.3 * 1 + 0.2 * 0.5)


def test_popular_reason_when_nothing_else_matches():
    up = next(i for i in build(taste(["western"]), popularity={UP.movie_id: 3}).items if i.title == "Up")
    assert up.reason == "Popular this week"


@pytest.mark.parametrize("plan, upgrade", [(None, {"Alien", "Dune", "Up"}), ("basic", {"Dune", "Up"}),
                                           ("standard", {"Dune"}), ("premium", set())])
def test_requires_upgrade_by_plan(plan, upgrade):
    rl = build(taste(["sci-fi"]), movies=[ALIEN, DUNE, UP], plan=plan)
    assert {i.title for i in rl.items if i.requires_upgrade} == upgrade


OTHER_GENRES = ["comedy", "crime", "war", "western", "music", "history", "mystery", "fantasy"]


def test_diversity_max_three_per_primary_genre_in_top10():
    dramas = [m(f"Drama {n}", ["drama"]) for n in range(8)]
    others = [m(f"Other {g}", [g]) for g in OTHER_GENRES]
    rl = build(taste(["drama"]), movies=dramas + others)
    top10 = [i.genres[0] for i in rl.items[:10]]
    assert top10.count("drama") == 3  # решта 5 драм з вищим score відкладено
    assert [i.genres[0] for i in rl.items[10:]].count("drama") == 5


def test_diversity_never_drops_movies():
    movies = [m(f"Drama {n}", ["drama"]) for n in range(8)] + [m(f"Comedy {n}", ["comedy"]) for n in range(8)]
    assert len(build(taste(["drama"]), movies=movies).items) == 16


def test_with_reasons_replaces_only_first_items():
    rl = build(taste(["sci-fi"]))
    updated = rl.with_reasons(["LLM one", "LLM two"])
    assert [i.reason for i in updated.items[:2]] == ["LLM one", "LLM two"]
    assert updated.items[2:] == rl.items[2:]
