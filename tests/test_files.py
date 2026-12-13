import os
import shutil
import threading
from datetime import datetime

import pytest
from pydantic import BaseModel

from tidewater.core.errors import InvalidFileError, MissingFileError
from tidewater.core.files import is_temp_name, now, point_link, read_json, write_json


class Item(BaseModel):
    n: int
    age: datetime


def test_age_format():
    assert Item(n=1, age=now()).model_dump_json().endswith('Z"}')
    assert now().microsecond == 0


def test_roundtrip(tmp_path):
    path = tmp_path / "a" / "b" / "item"
    item = Item(n=3, age=now())
    write_json(path, item)
    assert read_json(path, Item) == item
    assert os.listdir(path.parent) == ["item"]


def test_missing_and_invalid_are_distinct(tmp_path):
    with pytest.raises(MissingFileError):
        read_json(tmp_path / "nope", Item)
    (tmp_path / "bad").write_text('{"n": "x"}')
    with pytest.raises(InvalidFileError):
        read_json(tmp_path / "bad", Item)


def test_failed_validation_leaves_old_file(tmp_path):
    path = tmp_path / "item"
    write_json(path, Item(n=1, age=now()))
    before = path.read_bytes()
    with pytest.raises(ValueError):
        write_json(path, Item.model_construct(n="not a number", age=now()))
    assert path.read_bytes() == before
    assert os.listdir(tmp_path) == ["item"]


def test_reader_never_sees_partial_file(tmp_path):
    path = tmp_path / "item"
    write_json(path, Item(n=0, age=now()))
    errors = []
    done = threading.Event()

    def reader():
        while not done.is_set():
            try:
                read_json(path, Item)
            except Exception as e:
                errors.append(e)

    t = threading.Thread(target=reader)
    t.start()
    for i in range(1000):
        write_json(path, Item(n=i, age=now()))
    done.set()
    t.join()
    assert errors == []


def test_link_is_relative_and_survives_move(tmp_path):
    root = tmp_path / "root"
    target = root / "cache" / "item"
    write_json(target, Item(n=1, age=now()))
    link = root / "std" / "item"
    point_link(link, target)
    assert os.readlink(link) == "../cache/item"
    shutil.move(root, tmp_path / "moved")
    assert read_json(tmp_path / "moved" / "std" / "item", Item).n == 1


def test_link_to_link(tmp_path):
    point_link(tmp_path / "std" / "b", tmp_path / "std" / "a")
    assert os.readlink(tmp_path / "std" / "b") == "a"


def test_unchanged_link_is_left_alone(tmp_path):
    link = tmp_path / "std" / "item"
    point_link(link, tmp_path / "cache" / "item")
    inode = os.lstat(link).st_ino
    point_link(link, tmp_path / "cache" / "item")
    assert os.lstat(link).st_ino == inode


def test_repoint(tmp_path):
    link = tmp_path / "std" / "item"
    point_link(link, tmp_path / "cache" / "a")
    point_link(link, tmp_path / "cache" / "b")
    assert os.readlink(link) == "../cache/b"
    assert os.listdir(link.parent) == ["item"]


def test_temp_names(tmp_path):
    from tidewater.core.files import temp_name

    assert is_temp_name(temp_name(tmp_path / "meta").name)
    assert not is_temp_name("meta")
