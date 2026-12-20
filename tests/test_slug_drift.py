from slug_drift import readable_slug, slug_drifted, title_overlap


def test_hash_slug_is_kept():
    assert not readable_slug("story-144d73ab")
    assert not readable_slug("dmz-138a224d")
    assert not slug_drifted("story-144d73ab", "영화 암살자 논란", "김혜경 여사 골프 의혹")


def test_drifted_story_gets_new_slug():
    assert readable_slug("assassins-film-controversy")
    assert slug_drifted("assassins-film-controversy", "영화 '암살자(들)' 상영 논란", "김혜경 여사 태릉CC 골프 의혹 공방")


def test_same_story_reworded_keeps_slug():
    old = "한준호 행정안전부 장관 후보자 지명"
    new = "한준호 행정안전부 장관 임명"
    assert title_overlap(old, new) > 0.5
    assert not slug_drifted("han-junho-minister", old, new)


def test_missing_title_keeps_slug():
    assert not slug_drifted("assassins-film-controversy", None, "새 제목")
    assert not slug_drifted("assassins-film-controversy", "옛 제목", "")
