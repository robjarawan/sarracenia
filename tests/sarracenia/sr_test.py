from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import pytest
import os
import sys
import copy

from pathlib import Path
from tests.conftest import *

import sarracenia
import sarracenia.config
import sarracenia.sr

# =========================================================================== #
# ============= Unit tests for Issue1196 - default.inc feature ============== #
# =========================================================================== #

def _make_config_tree(tmp_path, component, default_content=None, config_content=None):
    """
    Create:

        <tmp_path>/<component>/default.inc
        <tmp_path>/<component>/test.conf

    Returns the component directory.
    """
    component_dir = tmp_path + '/' + component

    Path(component_dir).mkdir(parents=True, exist_ok=True)

    if default_content is not None:
        Path(component_dir + "/default.inc").write_text(default_content)

    if config_content is not None:
        Path(component_dir + "/test.conf").write_text(config_content)

    return component_dir


def _remove_config_tree(tmp_path, component):
    """
    Remove the entire temporary Sarracenia configuration tree.
    """
    component_dir = tmp_path + "/" + component

    for filename in ["default.inc", "test.conf"]:
        filepath = component_dir + "/" + filename

        if Path(filepath).exists():
            Path(filepath).unlink()

    if Path(component_dir).exists():
        Path(component_dir).rmdir()


def _make_global_state(tmp_path, components):
    """
    Create a minimal sr_GlobalState suitable for exercising _read_configs()
    without invoking the normal sr3 command-line startup machinery.
    """
    state = sarracenia.sr.sr_GlobalState.__new__(
        sarracenia.sr.sr_GlobalState
    )

    state.user_config_dir = str(tmp_path)

    state.components = components

    # _read_configs() uses options.action when building each cfgbody.
    state.options = copy.deepcopy(sarracenia.config.default_config())
    state.options.action = "start"

    return state

@pytest.mark.parametrize(
    "component",
    [
        "cpost",
        "cpump",
        "flow",
        "poll",
        "post",
        "report",
        "sarra",
        "sender",
        "subscribe",
        "shovel",
        "watch",
        "winnow"
    ],
)
def test_component_default_inc(component, monkeypatch):
    """
    default.inc should be loaded for every supported flow component.
    """

    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        component,
        default_content="fileEvents create,modify\n",
        config_content="exchange xs_Something\n",
    )

    try:
        state = _make_global_state(tmp_path, [component])

        state._read_configs()

        assert component in state.configs
        assert "test" in state.configs[component]

        options = state.configs[component]["test"]["options"]

        assert options.exchange == "xs_Something"
        assert options.fileEvents == {'modify', 'create'}
    finally:
        _remove_config_tree(tmp_path, component)


def test_component_default_inc_can_be_overridden_by_config(monkeypatch):
    """
    Values from <component>/default.inc are defaults and must be overridden
    by values explicitly specified in the component configuration.
    """
    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        "poll",
        default_content="retry_ttl 1d\n",
        config_content="retry_ttl 1h\n",
    )

    try:
        state = _make_global_state(tmp_path, ["poll"])

        state._read_configs()

        options = state.configs["poll"]["test"]["options"]

        assert options.retry_ttl == 3600
    finally:
        _remove_config_tree(tmp_path, "poll")


def test_component_default_inc_only_applies_to_its_component(monkeypatch):
    """
    A component's default.inc must not leak into another component.
    """
    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        "poll",
        default_content="retry_ttl 1h\n",
        config_content="exchange poll_exchange\n",
    )

    _make_config_tree(
        tmp_path,
        "sarra",
        default_content="retry_ttl 2h\n",
        config_content="exchange sarra_exchange\n",
    )

    try:
        state = _make_global_state(tmp_path, ["poll", "sarra"])

        state._read_configs()

        assert state.configs["poll"]["test"]["options"].retry_ttl == 3600
        assert state.configs["sarra"]["test"]["options"].retry_ttl == 7200
    finally:
        _remove_config_tree(tmp_path, "poll")
        _remove_config_tree(tmp_path, "sarra")

def test_component_default_inc_with_two_of_same_component(monkeypatch):
    """
    A component's default.inc must not leak into another component.
    """
    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        "sarra",
        default_content="retry_ttl 1h\n",
        config_content="exchange sarra_exchange1\n",
    )

    Path(tmp_path + "sarra/test1.conf").write_text("exchange sarra_exchange2\n")

    try:
        state = _make_global_state(tmp_path, ["sarra"])

        state._read_configs()

        assert state.configs["sarra"]["test"]["options"].retry_ttl == 3600
        assert state.configs["sarra"]["test"]["options"].exchange == 'sarra_exchange1'
        assert state.configs["sarra"]["test1"]["options"].retry_ttl == 3600
        assert state.configs["sarra"]["test1"]["options"].exchange == 'sarra_exchange2'
    finally:
        Path(tmp_path + "sarra/test1.conf").unlink()
        _remove_config_tree(tmp_path, "sarra")


def test_default_inc_is_not_a_configuration(monkeypatch):
    """
    default.inc is an include/default file and must not itself appear as a
    configuration.
    """
    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        "poll",
        default_content="exchange xs_Something\n",
        config_content="accept .*\n",
    )

    try:
        state = _make_global_state(tmp_path, ["poll"])

        state._read_configs()

        assert "test" in state.configs["poll"]
        assert "default" not in state.configs["poll"]
    finally:
        _remove_config_tree(tmp_path, "poll")


def test_default_inc_is_optional(monkeypatch):
    """
    A component without a default.inc must continue to load normally.
    """
    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        "poll",
        default_content=None,
        config_content="exchange configured_exchange\n",
    )

    try:
        state = _make_global_state(tmp_path, ["poll"])

        state._read_configs()

        assert "test" in state.configs["poll"]
        assert (
            state.configs["poll"]["test"]["options"].exchange
            == "configured_exchange"
        )
    finally:
        _remove_config_tree(tmp_path, "poll")


def test_default_inc_nested_include(monkeypatch):
    """
    A nested include file inside default.inc should parse properly
    """
    tmp_path = '/tmp/'
    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    component_dir = tmp_path + "/poll"
    Path(component_dir).mkdir()

    Path(component_dir + "/default.inc").write_text(
        "include nested.inc\n"
    )

    Path(component_dir + "/nested.inc").write_text(
        "retry_ttl 3h\n"
    )

    Path(component_dir + "/test.conf").write_text(
        "exchange my_exchange\n"
    )

    try:
        state = _make_global_state(tmp_path, ["poll"])
        state._read_configs()

        options = state.configs["poll"]["test"]["options"]

        assert options.retry_ttl == 10800
        assert options.exchange == "my_exchange"
    finally:
        Path(component_dir + "/nested.inc").unlink()
        _remove_config_tree(tmp_path, "poll")


def test_default_inc_nested_include_can_be_overridden():
    """
    A nested include file inside default.inc should have its values ignored if the configuration overrides that value
    """
    tmp_path = '/tmp'
    component_dir = tmp_path + "/poll"
    Path(component_dir).mkdir()

    Path(component_dir + "/default.inc").write_text(
        "include nested.inc\n"
    )

    Path(component_dir + "/nested.inc").write_text(
        "retry_ttl 3h\n"
    )

    Path(component_dir + "/test.conf").write_text(
        "retry_ttl 30m\n"
    )

    try:
        state = _make_global_state(tmp_path, ["poll"])
        state._read_configs()

        options = state.configs["poll"]["test"]["options"]

        assert options.retry_ttl == 1800
    finally:
        Path(component_dir + "/nested.inc").unlink()
        _remove_config_tree(tmp_path, "poll")

def test_one_config_applies_component_default_inc(monkeypatch):
    """
    one_config() should apply the component's default.inc when a
    configuration is loaded directly at runtime.
    """
    monkeypatch.setattr(sys, "argv", ["sr3 start poll/test"])
    tmp_path = "/tmp/"

    monkeypatch.setattr(
        sarracenia.config,
        "get_user_config_dir",
        lambda: str(tmp_path)
    )

    _make_config_tree(
        tmp_path,
        "poll",
        default_content="retry_ttl 3h\n",
        config_content="exchange my_exchange\n",
    )

    try:
        config = sarracenia.config.one_config(
            "poll",
            "test",
            "start"
        )

        assert config.retry_ttl == 10800
        assert config.exchange == "my_exchange"

    finally:
        _remove_config_tree(tmp_path, "poll")
# =========================================================================== #
# ========= Unit tests for sarracenia.sr.cleanup() leaving options alone ===== #
# =========================================================================== #

def test_cleanup_does_not_modify_options(tmp_path, monkeypatch):
    """cleanup() builds a dict for Moth.subFactory from o.dictify(), which
       returns o.__dict__. Overrides must not be written back into o.
    """
    class Opts:
        def dictify(self):
            return self.__dict__

        def finalize(self):
            pass

    broker = SimpleNamespace(url=SimpleNamespace(hostname='h'))
    o = Opts()
    o.broker = 'amqp://u@h/'
    o.credentials = Mock()
    o.credentials.get = Mock(return_value=(True, broker))
    o.subscriptions = [{'queue': {'name': 'q_u.test', 'tlsRigour': 'normal'}, 'orig': True}]
    o.publishers = []
    o.tlsRigour = 'normal'
    orig_subscriptions = o.subscriptions
    orig_credentials = o.credentials

    qdc = Mock()
    seen = {}
    def fake_subFactory(d):
        seen.update(d)
        return qdc
    monkeypatch.setattr(sarracenia.moth.Moth, 'subFactory', fake_subFactory)

    sr = object.__new__(sarracenia.sr.sr_GlobalState)
    sr.leftovers = []
    sr._action_all_configs = False
    sr.validate_dangerWillRobinson = Mock(return_value=True)
    sr.filtered_configurations = ['cpost/t']
    sr.please_stop = False
    sr.options = SimpleNamespace(dry_run=False)
    sr.brokers = {}
    sr.status_active = ['run', 'part']
    sr.configs = {'cpost': {'t': {'status': 'stop', 'options': o}}}
    sr._set_state_dir = Mock(return_value=str(tmp_path))

    assert sr.cleanup()

    assert seen['broker'] is broker
    assert seen['subscriptions'] == [orig_subscriptions[0]]
    assert o.broker == 'amqp://u@h/'
    assert o.subscriptions is orig_subscriptions
    assert 'subscription_index' not in o.__dict__
    assert 'exchangeDeclare' not in o.__dict__
    assert 'message_strategy' not in o.__dict__
    assert o.credentials is orig_credentials

# =========================================================================== #
# ============================== End of Tests =============================== #
# =========================================================================== #
        
        
# =========================================================================== #
# ============= Unit tests for sarracenia.sr.SR._tag_progress() ============= #
# =========================================================================== #

def make_sr(tmp_path):
    sr = object.__new__(sarracenia.sr.sr_GlobalState)
    sr.user_cache_dir = str(tmp_path)
    sr.hostdir = "test-host"
    sr.configs = {}
    return sr

def test_tag_progress_creates_marker(tmp_path):
    sr = make_sr(tmp_path)
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=False)
            }
        }
    }

    result = sr._tag_progress(
        "subscribe",
        "amis",
        "starting",
        ending=False
    )

    marker = tmp_path / "subscribe" / "amis" / "starting"

    assert result is True
    assert marker.exists()
    assert marker.read_text()

def test_tag_progress_returns_false_when_marker_already_exists(tmp_path):
    sr = make_sr(tmp_path)
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=False)
            }
        }
    }

    marker = tmp_path / "subscribe" / "amis" / "starting"
    marker.parent.mkdir(parents=True)
    marker.write_text("timestamp")

    assert sr._tag_progress("subscribe", "amis", "starting", False) is False

def test_tag_progress_returns_false_when_removing_missing_marker(tmp_path):
    sr = make_sr(tmp_path)
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=False)
            }
        }
    }

    assert sr._tag_progress("subscribe", "amis", "starting", True) is False

def test_tag_progress_uses_host_directory(tmp_path):
    sr = make_sr(tmp_path)
    sr.hostdir = "my-host"
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=True)
            }
        }
    }

    sr._tag_progress("subscribe", "amis", "starting", False)

    marker = tmp_path / "my-host" / "subscribe" / "amis" / "starting"
    assert marker.exists()

# =========================================================================== #
# ============================== End of Tests =============================== #
# =========================================================================== #



# =========================================================================== #
# ================ Unit tests for sarracenia.sr.SR.disabled() =============== #
# =========================================================================== #

def make_disable_sr():
    sr = object.__new__(sarracenia.sr.sr_GlobalState)
    sr.leftovers = []
    sr._action_all_configs = False
    sr.filtered_configurations = []
    sr.please_stop = False
    sr.configs = {}
    sr.states = {}
    sr._tag_progress = Mock(return_value=True)
    return sr

def test_disable_tags_stopped_configuration():
    sr = make_disable_sr()
    sr.filtered_configurations = ["subscribe/amis"]
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": object()
            }
        }
    }
    sr.states = {
        "subscribe": {
            "amis": {
                "instance_pids": {}
            }
        }
    }

    sr.disable()

    sr._tag_progress.assert_called_once_with(
        "subscribe",
        "amis",
        "disabled",
        ending=False
    )

def test_disable_skips_running_configuration():
    sr = make_disable_sr()
    sr.filtered_configurations = ["subscribe/amis"]
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": object()
            }
        }
    }
    sr.states = {
        "subscribe": {
            "amis": {
                "instance_pids": {1: 12345}
            }
        }
    }

    sr.disable()

    sr._tag_progress.assert_not_called()

def test_disable_returns_when_leftovers_exist():
    sr = make_disable_sr()
    sr.leftovers = ["missing"]
    sr._action_all_configs = False

    sr.disable()

    sr._tag_progress.assert_not_called()

# =========================================================================== #
# ============================== End of Tests =============================== #
# =========================================================================== #



# =========================================================================== #
# ================ Unit tests for sarracenia.sr.SR._statehost_dir() ========= #
# =========================================================================== #

def test_statehost_dir_uses_host_directory_when_enabled(tmp_path):
    sr = make_sr(tmp_path)
    sr.hostdir = "my-host"
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=True)
            }
        }
    }

    assert sr._set_state_dir("subscribe", "amis") == str(tmp_path / "my-host" / "subscribe" / "amis")


def test_statehost_dir_uses_standard_cache_dir_when_disabled(tmp_path):
    sr = make_sr(tmp_path)
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=False)
            }
        }
    }

    assert sr._set_state_dir("subscribe", "amis") == str(tmp_path / "subscribe" / "amis")


def test_enable_and_disable_use_statehost_directory(tmp_path):
    sr = make_sr(tmp_path)
    sr.hostdir = "my-host"
    sr.leftovers = []
    sr._action_all_configs = False
    sr.filtered_configurations = ["subscribe/amis"]
    sr.please_stop = False
    sr.states = {
        "subscribe": {
            "amis": {
                "instance_pids": {}
            }
        }
    }
    sr.configs = {
        "subscribe": {
            "amis": {
                "options": SimpleNamespace(statehost=True)
            }
        }
    }

    state_dir = tmp_path / "my-host" / "subscribe" / "amis"
    state_dir.mkdir(parents=True)
    disabled_marker = state_dir / "disabled"
    disabled_marker.write_text("disabled")

    sr.enable()
    assert not disabled_marker.exists()

    sr.disable()
    marker = state_dir / "disabled"
    assert marker.exists()
    assert marker.read_text()


# =========================================================================== #
# ======= start() and sanity() running at the same time (start/sanity) ====== #
# =========================================================================== #

def make_start_sanity_sr(status):
    sr = object.__new__(sarracenia.sr.sr_GlobalState)
    sr.leftovers = []
    sr._action_all_configs = True
    sr.filtered_configurations = ["flow/t"]
    sr.please_stop = False
    sr.options = SimpleNamespace(dry_run=False)
    sr.configs = {"flow": {"t": {"status": status, "instances": 1,
                                 "options": SimpleNamespace(instances=1)}}}
    sr.states = {"flow": {"t": {"instance_pids": {}}}}
    sr.flux = {}
    sr.strays = {}
    sr.missing = []
    sr._find_component_path = Mock(return_value="instance.py")
    sr._tag_progress = Mock(return_value=True)
    sr._launch_instance = Mock()
    return sr


def test_start_rereads_state_after_waiting_for_sanity(monkeypatch):
    """ sr3 start read the config as stopped in __init__, then waited while
        sr3 sanity started it. It has to look again instead of launching a
        second copy.
    """
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("stopped")
    sr._check_sanitizing = Mock(side_effect=[True, False, False])
    sr._pid_file_count = Mock(return_value=1)

    def sanity_started_it():
        sr.configs["flow"]["t"]["status"] = "running"
    sr._refresh_state = Mock(side_effect=sanity_started_it)

    sr.start()

    sr._launch_instance.assert_not_called()
    sr._refresh_state.assert_called_once()


def test_start_launches_configuration_still_stopped_after_reread(monkeypatch):
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("stopped")
    sr._check_sanitizing = Mock(return_value=False)
    sr._pid_file_count = Mock(return_value=1)
    sr._refresh_state = Mock()

    sr.start()

    sr._launch_instance.assert_called_once_with("instance.py", "flow", "t", 1)


def test_start_waits_for_sanity_that_begins_while_it_rereads(monkeypatch):
    """ no marker when start first looked, but sanity wrote it while start was
        reading the process table. start has to wait for it and look again.
    """
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("stopped")
    sr._check_sanitizing = Mock(side_effect=[False, True, False, False])
    sr._pid_file_count = Mock(return_value=1)
    looks = []

    def look():
        looks.append(1)
        if len(looks) == 2:
            sr.configs["flow"]["t"]["status"] = "running"
    sr._refresh_state = Mock(side_effect=look)

    sr.start()

    assert len(looks) == 2
    sr._launch_instance.assert_not_called()


def test_sanity_keeps_marker_until_started_instances_write_pid_files(monkeypatch):
    """ the sanitizing marker is what makes sr3 start wait, so it can only be
        removed once the instances sanity started can be seen as running.
    """
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("missing")
    # without options, sanity skips the on_sanity callbacks of the config
    del sr.configs["flow"]["t"]["options"]
    sr.missing = [("flow", "t", 1)]
    for name in ["_find_missing_instances", "_clean_missing_proc_state",
                 "_read_states", "_resolve", "_read_procs", "_refresh_state"]:
        setattr(sr, name, Mock())
    pid_files = {"count": 0}
    sr._start_missing = Mock(return_value=[("flow", "t", 1)])
    # the new instance writes its pid file a few polls after it is launched
    def count_pid_files(c, cfg):
        pid_files["count"] += 1
        return 1 if pid_files["count"] > 3 else 0
    sr._pid_file_count = Mock(side_effect=count_pid_files)
    marker_removed_with = []
    def tag_sanity(ending):
        if ending:
            marker_removed_with.append(sr._pid_file_count("flow", "t"))
    sr._tag_sanity = Mock(side_effect=tag_sanity)

    sr.sanity()

    sr._start_missing.assert_called_once()
    assert marker_removed_with == [1]


def test_sanity_backs_off_when_a_start_began_before_its_marker():
    """ start checked for the marker before sanity wrote it and is launching.
        sanity looks again after writing the marker and leaves it alone.
    """
    sr = make_start_sanity_sr("missing")
    del sr.configs["flow"]["t"]["options"]
    sr.missing = [("flow", "t", 1)]
    for name in ["_find_missing_instances", "_clean_missing_proc_state",
                 "_read_states", "_resolve", "_read_procs"]:
        setattr(sr, name, Mock())
    calls = Mock()

    def start_in_progress():
        sr.flux = {"flow/t": "starting"}
    calls._refresh_state.side_effect = start_in_progress
    sr._refresh_state = calls._refresh_state
    sr._tag_sanity = calls._tag_sanity
    sr._start_missing = Mock(return_value=[])
    sr._pid_file_count = Mock(return_value=1)

    sr.sanity()

    sr._start_missing.assert_not_called()
    # the look has to come after the marker is written, or a start that
    # checked just before it would still be missed
    assert calls.mock_calls[:2] == [call._tag_sanity(ending=False), call._refresh_state()]
    assert calls.mock_calls[-1] == call._tag_sanity(ending=True)


def test_start_missing_returns_only_launched_instances():
    """ sanity waits for the pid files of what _start_missing returns, so an
        instance that failed to launch must not be in the list.
    """
    sr = make_start_sanity_sr("missing")
    sr.filtered_configurations = ["flow/t", "flow/u"]
    sr.configs["flow"]["u"] = dict(sr.configs["flow"]["t"])
    sr.missing = [("flow", "t", 1), ("flow", "u", 1), ("flow", "other", 1)]
    sr._launch_instance = Mock(side_effect=lambda path, c, cfg, i: cfg == "t")

    with patch.object(sarracenia.sr.time, "sleep"):
        launched = sr._start_missing()

    assert launched == [("flow", "t", 1)]


def test_refresh_state_reads_everything_init_reads():
    sr = object.__new__(sarracenia.sr.sr_GlobalState)
    sr.user_cache_dir = "/nonexistent-cache"
    sr.invoking_directory = os.getcwd()
    calls = Mock()
    for name in ["_read_procs", "_read_states", "_read_logs", "_resolve",
                 "_find_missing_instances"]:
        setattr(sr, name, getattr(calls, name))

    sr._refresh_state()

    assert [c[0] for c in calls.mock_calls] == ["_read_procs", "_read_states",
        "_read_logs", "_resolve", "_find_missing_instances"]


def test_refresh_state_returns_to_invoking_directory(tmp_path, monkeypatch):
    sr = object.__new__(sarracenia.sr.sr_GlobalState)
    sr.user_cache_dir = str(tmp_path / "cache")
    sr.invoking_directory = str(tmp_path)
    os.makedirs(sr.user_cache_dir)
    monkeypatch.chdir(tmp_path)
    for name in ["_read_procs", "_read_logs", "_resolve", "_find_missing_instances"]:
        setattr(sr, name, Mock())
    # the state readers leave the process in the cache directory
    sr._read_states = Mock(side_effect=lambda: os.chdir(sr.user_cache_dir))

    sr._refresh_state()

    assert os.getcwd() == str(tmp_path)


def test_wait_for_pid_files_gives_up_after_timeout(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(sarracenia.sr.time, "time", lambda: clock["now"])
    def sleep(s):
        clock["now"] += s
    monkeypatch.setattr(sarracenia.sr.time, "sleep", sleep)
    sr = make_start_sanity_sr("missing")
    sr._pid_file_count = Mock(return_value=0)

    sr._wait_for_pid_files([("flow", "t", 1)], timeout=30)

    assert 30 <= clock["now"] - 1000.0 <= 32


def test_launch_instance_reports_whether_it_launched(tmp_path, monkeypatch):
    """ sanity only waits for pid files of instances this says were launched. """
    sr = make_start_sanity_sr("missing")
    del sr._launch_instance
    sr.user_cache_dir = str(tmp_path)
    sr.configs["flow"]["t"]["options"] = SimpleNamespace(
        instances=1, logStdout=False, statehost=False)
    monkeypatch.setattr(sarracenia.sr.sys, "argv", ["sr3", "sanity"])
    with patch.object(sarracenia.sr.subprocess, "Popen") as popen:
        assert sr._launch_instance("/x/sr_flow.py", "flow", "t", 1) is True
        popen.side_effect = OSError("cannot execute")
        assert sr._launch_instance("/x/sr_flow.py", "flow", "t", 1) is False


def test_sanity_removes_marker_when_reread_fails():
    """ start and stop wait on the marker with no timeout, so an error while
        sanity holds it must not leave it behind.
    """
    sr = make_start_sanity_sr("missing")
    sr._refresh_state = Mock(side_effect=FileNotFoundError("log rotated away"))
    sr._tag_sanity = Mock()
    with pytest.raises(FileNotFoundError):
        sr.sanity()
    assert sr._tag_sanity.mock_calls == [call(ending=False), call(ending=True)]


def test_wait_for_pid_files_waits_longer_for_a_mass_relaunch(monkeypatch, caplog):
    """ instances launched together share the CPU: on one CPU, 60 of them
        write no pid file for about 45 s, then all of them at once.
    """
    clock = {"now": 1000.0}
    monkeypatch.setattr(sarracenia.sr.time, "time", lambda: clock["now"])
    def sleep(s):
        clock["now"] += s
    monkeypatch.setattr(sarracenia.sr.time, "sleep", sleep)
    sr = make_start_sanity_sr("missing")
    names = ["t%02d" % n for n in range(60)]
    sr.configs = {"flow": {n: {"instances": 1} for n in names}}
    sr._pid_file_count = Mock(
        side_effect=lambda c, cfg: 1 if clock["now"] - 1000.0 >= 45 else 0)

    sr._wait_for_pid_files([("flow", n, 1) for n in names])

    assert clock["now"] - 1000.0 >= 45
    assert "have not written pid files" not in caplog.text


def test_wait_for_pid_files_waits_for_every_instance(monkeypatch):
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("missing")
    sr.configs["flow"]["t"]["instances"] = 2
    sr._pid_file_count = Mock(side_effect=[1, 1, 2])
    sr._wait_for_pid_files([("flow", "t", 1), ("flow", "t", 2)])
    assert sr._pid_file_count.call_count == 3


def test_wait_for_pid_files_stops_when_asked(monkeypatch):
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("missing")
    sr.please_stop = True
    sr._pid_file_count = Mock(return_value=0)
    sr._wait_for_pid_files([("flow", "t", 1)])
    sr._pid_file_count.assert_not_called()


def test_wait_for_pid_files_gives_up_before_the_next_sanity(monkeypatch):
    """ instances that never write a pid file must not hold the marker into
        the next */2 cron sanity run.
    """
    clock = {"now": 1000.0}
    monkeypatch.setattr(sarracenia.sr.time, "time", lambda: clock["now"])
    def sleep(s):
        clock["now"] += s
    monkeypatch.setattr(sarracenia.sr.time, "sleep", sleep)
    sr = make_start_sanity_sr("missing")
    names = ["t%03d" % n for n in range(300)]
    sr.configs = {"flow": {n: {"instances": 1} for n in names}}
    sr._pid_file_count = Mock(return_value=0)

    sr._wait_for_pid_files([("flow", n, 1) for n in names])

    assert clock["now"] - 1000.0 <= 92


# =========================================================================== #
# ============================== End of Tests =============================== #
# =========================================================================== #


def test_stop_rereads_state_after_waiting_for_sanity(monkeypatch):
    """ sr3 stop read an empty process table, then waited while sanity started
        the config. It has to look again, or it says "already stopped", removes
        the new pid files and leaves the instances running.
    """
    monkeypatch.setattr(sarracenia.sr.time, "sleep", lambda s: None)
    sr = make_start_sanity_sr("missing")
    sr.options.dangerWillRobinson = 0
    sr.status_active = ["running"]
    sr.procs = {}
    sr._check_sanitizing = Mock(side_effect=[True, False])
    sr._cfg_running_foreground = Mock(return_value=False)
    for name in ["_clean_missing_proc_state", "_find_missing_instances",
                 "_read_states", "_resolve"]:
        setattr(sr, name, Mock())

    def sanity_started_it():
        sr.procs = {4242: {"claimed": True, "create_time": 0, "cmdline": []}}
        sr.states["flow"]["t"]["instance_pids"] = {1: 4242}
        sr.configs["flow"]["t"]["status"] = "running"
    sr._refresh_state = Mock(side_effect=sanity_started_it)

    def stopped():
        sr.procs = {}
        sr.states["flow"]["t"]["instance_pids"] = {}
    sr._read_procs = Mock(side_effect=stopped)

    with patch.object(sarracenia.sr, "signal_pid") as signal_pid:
        assert sr.stop() == 0

    signal_pid.assert_called_once_with(4242, sarracenia.sr.signal.SIGTERM)
