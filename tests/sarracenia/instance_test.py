import os

import pytest
from tests.conftest import *
#from unittest.mock import Mock

import sarracenia.config
import sarracenia.instance


def test_remove_own_pid_file_removes_ours(tmp_path):
    pid_file = tmp_path / "flow_t_01.pid"
    pid_file.write_text(str(os.getpid()))

    sarracenia.instance.remove_own_pid_file(str(pid_file))

    assert not pid_file.exists()


def test_remove_own_pid_file_keeps_file_of_another_copy(tmp_path):
    """ sanity starts a new copy, then stops the old one. If the old one removed
        the new pid file, the next sanity would start and stop them all over again.
    """
    pid_file = tmp_path / "flow_t_01.pid"
    pid_file.write_text(str(os.getpid() + 1))

    sarracenia.instance.remove_own_pid_file(str(pid_file))

    assert pid_file.read_text() == str(os.getpid() + 1)


def test_remove_own_pid_file_accepts_missing_file(tmp_path):
    sarracenia.instance.remove_own_pid_file(str(tmp_path / "gone.pid"))
