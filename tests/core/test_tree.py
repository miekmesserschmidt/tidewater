import json
import os
import threading

import pytest

from domeoftherock.tree import Tree


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    return Tree(root)


def read(tree, path):
    return (tree.root / path).read_text()


# publish


def test_publish_dict_is_one_json_line(tree):
    assert tree.publish("data/location/ip", {"lat": -26.2, "lon": 28.05})
    assert read(tree, "data/location/ip") == '{"lat": -26.2, "lon": 28.05}\n'


def test_publish_list_is_json_lines(tree):
    tree.publish("data/x", [{"v": 1}, {"v": 2}])
    assert read(tree, "data/x") == '{"v": 1}\n{"v": 2}\n'


def test_publish_empty_list_is_empty_file(tree):
    tree.publish("data/x", [])
    assert read(tree, "data/x") == ""


def test_publish_keeps_non_ascii_as_utf8(tree):
    tree.publish("data/x", {"unit": "°C"})
    assert (tree.root / "data/x").read_bytes() == '{"unit": "°C"}\n'.encode()


def test_publish_rejects_nan_and_scalars(tree):
    with pytest.raises(ValueError):
        tree.publish("data/x", {"v": float("nan")})
    with pytest.raises(TypeError):
        tree.publish("data/x", 3)
    assert not (tree.root / "data/x").exists()


def test_unchanged_publish_keeps_content_and_bumps_mtime(tree):
    tree.publish("data/x", {"v": 1})
    full = tree.root / "data/x"
    os.utime(full, (1_000_000, 1_000_000))
    inode = full.stat().st_ino

    assert not tree.publish("data/x", {"v": 1})
    assert read(tree, "data/x") == '{"v": 1}\n'
    assert full.stat().st_mtime > 1_000_000
    assert full.stat().st_ino == inode  # not rewritten


def test_changed_publish_returns_true(tree):
    tree.publish("data/x", {"v": 1})
    assert tree.publish("data/x", {"v": 2})
    assert read(tree, "data/x") == '{"v": 2}\n'


def test_publish_leaves_no_temp_files(tree):
    for v in range(5):
        tree.publish("data/x", {"v": v})
    assert os.listdir(tree.root / "data") == ["x"]


def test_publish_replaces_a_link_rather_than_writing_through_it(tree):
    tree.publish("data/target", {"v": 1})
    tree.link("data/x", "data/target")
    assert tree.publish("data/x", {"v": 1})
    assert not (tree.root / "data/x").is_symlink()
    assert read(tree, "data/target") == '{"v": 1}\n'


def test_reader_never_sees_partial_json(tree):
    small = [{"v": 1}]
    large = [{"v": i, "pad": "x" * 200} for i in range(500)]
    tree.publish("data/x", small)
    stop = threading.Event()
    reads, failures = [], []

    def reader():
        while not stop.is_set():
            text = read(tree, "data/x")
            try:
                records = [json.loads(line) for line in text.splitlines()]
                assert len(records) in (len(small), len(large))
            except (ValueError, AssertionError) as e:
                failures.append(e)
            reads.append(1)

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        for i in range(300):
            tree.publish("data/x", large if i % 2 else small)
    finally:
        stop.set()
        thread.join()
    assert reads
    assert not failures


# link


def test_link_is_relative_and_resolves(tree):
    tree.publish("data/location/ip", {"lat": 1, "lon": 2})
    assert tree.link("std/location", "data/location/ip")
    full = tree.root / "std/location"
    assert os.readlink(full) == "../data/location/ip"
    assert json.loads(full.read_text()) == {"lat": 1, "lon": 2}


def test_relinking_the_same_target_changes_nothing(tree):
    tree.link("std/location", "data/location/ip")
    assert not tree.link("std/location", "data/location/ip")
    assert tree.link("std/location", "data/location/system")


def test_link_may_dangle(tree):
    assert tree.link("std/location", "data/location/ip")
    assert os.path.islink(tree.root / "std/location")


def test_link_under_a_linked_directory_resolves(tree):
    (tree.root / "data").mkdir()
    os.symlink("data", tree.root / "alias")
    tree.publish("data/t", {"v": 1})
    tree.link("alias/x", "data/t")
    assert read(tree, "data/x") == '{"v": 1}\n'


def test_link_swap_never_leaves_a_missing_link(tree):
    tree.link("std/x", "data/a")
    stop = threading.Event()
    reads, missing = [], []

    def reader():
        while not stop.is_set():
            try:
                os.readlink(tree.root / "std/x")
            except FileNotFoundError as e:
                missing.append(e)
            reads.append(1)

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        for i in range(200):
            tree.link("std/x", "data/b" if i % 2 else "data/a")
    finally:
        stop.set()
        thread.join()
    assert reads
    assert not missing
    assert os.listdir(tree.root / "std") == ["x"]


# remove


def test_remove_file(tree):
    tree.publish("data/x", {"v": 1})
    assert tree.remove("data/x")
    assert not (tree.root / "data/x").exists()


def test_remove_link_keeps_target(tree):
    tree.publish("data/t", {"v": 1})
    tree.link("std/x", "data/t")
    assert tree.remove("std/x")
    assert not os.path.lexists(tree.root / "std/x")
    assert (tree.root / "data/t").exists()


def test_remove_directory(tree):
    tree.publish("data/sun/home/sunrise", {"time": None})
    tree.publish("data/sun/home/sunset", {"time": None})
    assert tree.remove("data/sun/home")
    assert os.listdir(tree.root / "data/sun") == []


def test_remove_missing_changes_nothing(tree):
    assert not tree.remove("data/nothing")


# adopt


def write_outside(tree, path, text):
    full = tree.root / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)


def test_adopt_announces_new_and_changed_content_once(tree):
    write_outside(tree, "data/location/home", '{"lat": 1, "lon": 2}')
    assert tree.adopt("data/location/home")
    assert not tree.adopt("data/location/home")
    write_outside(tree, "data/location/home", '{"lat": 3, "lon": 4}')
    assert tree.adopt("data/location/home")


def test_adopt_after_own_publish_changes_nothing(tree):
    tree.publish("data/location/home", {"lat": 1, "lon": 2})
    assert not tree.adopt("data/location/home")


def test_adopt_after_remove_announces_again(tree):
    tree.publish("data/location/home", {"lat": 1, "lon": 2})
    tree.remove("data/location")
    tree.publish("data/location/other", {"lat": 0, "lon": 0})
    write_outside(tree, "data/location/home", '{"lat": 1, "lon": 2}\n')
    assert tree.adopt("data/location/home")


def test_adopt_does_not_rewrite(tree):
    write_outside(tree, "data/location/home", "not json")
    tree.adopt("data/location/home")
    assert read(tree, "data/location/home") == "not json"


# paths that leave the root


@pytest.mark.parametrize(
    "path", ["../x", "/etc/passwd", "data/../../x", "data/..", "", "."]
)
def test_paths_outside_the_root_are_refused(tree, path):
    for operation in (
        lambda: tree.publish(path, {}),
        lambda: tree.link(path, "data/x"),
        lambda: tree.link("std/x", path),
        lambda: tree.remove(path),
        lambda: tree.adopt(path),
    ):
        with pytest.raises(ValueError):
            operation()


def test_paths_through_a_link_out_of_the_root_are_refused(tree, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, tree.root / "out")
    with pytest.raises(ValueError):
        tree.publish("out/x", {})
    with pytest.raises(ValueError):
        tree.remove("out/x")
    assert os.listdir(outside) == []


def test_link_to_outside_can_still_be_removed(tree, tmp_path):
    os.symlink(tmp_path, tree.root / "out")
    assert tree.remove("out")
    assert tmp_path.exists()
