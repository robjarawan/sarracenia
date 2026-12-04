"""
on_vip_change is called once when the node loses the vip and once when it gets it back.
https://github.com/MetPX/sarracenia/issues/1833
"""

import os
from unittest.mock import MagicMock

from sarracenia.flow import Flow


def make_flow(tmp_path, component):
    flow = MagicMock()
    flow.o = MagicMock()
    flow.o.component = component
    flow.o.vip = ['10.99.99.1']
    flow.o.novipFilename = str(tmp_path / 'test.noVip')
    flow._logLevel_debug = False
    flow.had_vip = True
    flow.plugin = MagicMock()
    flow.plugins = {'on_vip_change': [flow.plugin]}
    flow._runCallbacksVipChange = lambda have_vip: Flow._runCallbacksVipChange(flow, have_vip)
    return flow


def run_sequence(flow, vips):
    for v in vips:
        flow.has_vip = MagicMock(return_value=v)
        Flow._run_vip_update(flow)


def test_subscribe_vip_lost_and_back(tmp_path):
    flow = make_flow(tmp_path, 'subscribe')

    run_sequence(flow, ['10.99.99.1', [], [], []])
    assert [c.args for c in flow.plugin.call_args_list] == [(False,)]
    assert not flow.had_vip
    # only poll writes the noVip file
    assert not os.path.exists(flow.o.novipFilename)

    run_sequence(flow, ['10.99.99.1', '10.99.99.1'])
    assert [c.args for c in flow.plugin.call_args_list] == [(False,), (True,)]
    assert flow.had_vip


def test_poll_vip_lost_and_back(tmp_path):
    flow = make_flow(tmp_path, 'poll')

    run_sequence(flow, [[]])
    assert [c.args for c in flow.plugin.call_args_list] == [(False,)]
    assert os.path.exists(flow.o.novipFilename)

    run_sequence(flow, ['10.99.99.1'])
    assert [c.args for c in flow.plugin.call_args_list] == [(False,), (True,)]
    assert not os.path.exists(flow.o.novipFilename)


def test_no_change_no_call(tmp_path):
    flow = make_flow(tmp_path, 'sarra')

    run_sequence(flow, ['10.99.99.1'] * 3)
    flow.plugin.assert_not_called()


def test_crashing_plugin_does_not_stop_others(tmp_path):
    flow = make_flow(tmp_path, 'subscribe')
    bad = MagicMock(side_effect=RuntimeError('boom'))
    flow.plugins['on_vip_change'] = [bad, flow.plugin]

    run_sequence(flow, [[]])
    bad.assert_called_once_with(False)
    flow.plugin.assert_called_once_with(False)


def test_on_vip_change_is_registered_by_loadCallbacks():
    """the entry point must be in flowcb.entry_points, or Flow never calls it."""
    import sarracenia.flowcb
    from unittest.mock import patch

    class VipWatcher(sarracenia.flowcb.FlowCB):
        def __init__(self):
            self.seen = []

        def on_vip_change(self, have_vip):
            self.seen.append(have_vip)

    plugin = VipWatcher()
    flow = MagicMock()
    flow.o.imports = []
    flow.plugins = {e: [] for e in sarracenia.flowcb.entry_points}

    with patch('sarracenia.flowcb.load_library', return_value=plugin):
        assert Flow.loadCallbacks(flow, ['VipWatcher'])

    assert flow.plugins['on_vip_change'] == [plugin.on_vip_change]
    flow._logLevel_debug = False
    Flow._runCallbacksVipChange(flow, False)
    assert plugin.seen == [False]


def test_plain_flowcb_reads_has_vip():
    """a plugin that does not implement on_vip_change can read self.has_vip (True at start-up)."""
    import types
    import sarracenia.flowcb
    from unittest.mock import patch

    plugin = sarracenia.flowcb.FlowCB(types.SimpleNamespace())
    assert plugin.has_vip is True

    flow = MagicMock()
    flow.o.imports = []
    flow.plugins = {e: [] for e in sarracenia.flowcb.entry_points}
    with patch('sarracenia.flowcb.load_library', return_value=plugin):
        assert Flow.loadCallbacks(flow, ['FlowCB'])

    flow._logLevel_debug = False
    Flow._runCallbacksVipChange(flow, False)
    assert plugin.has_vip is False
    Flow._runCallbacksVipChange(flow, True)
    assert plugin.has_vip is True
