import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import paho.mqtt.client
import sarracenia.moth.mqtt


def make_mqtt_userdata():
    """Create the minimum subscriber state required by MQTT callbacks."""
    userdata = SimpleNamespace()
    userdata.pending_subs = set()
    userdata.connect_in_progress = True
    userdata.connected = False
    userdata.subscribe_in_progress = 0
    userdata.subscribe_mutex = threading.Lock()

    userdata.o = {
        'subscriptions': [{
            'queue': {'qos': 1},
            'broker': None,
            'bindings': [
                {'topic': 'topic/one'},
                {'topic': 'topic/two'}
            ],
            'bindings_to_remove': [
                {'topic': 'topic/old'}
            ]
        }],
        'subscription_index': 0
    }

    userdata.metricsConnect = MagicMock()
    userdata.metricsDisconnect = MagicMock()

    return userdata


def make_mqtt_client():
    client = MagicMock()
    client._client_id = b'test-client'

    client.subscribe.side_effect = [
        (paho.mqtt.client.MQTT_ERR_SUCCESS, 1),
        (paho.mqtt.client.MQTT_ERR_SUCCESS, 2)
    ]

    client.unsubscribe.return_value = (
        paho.mqtt.client.MQTT_ERR_SUCCESS, 3
    )

    return client


def test_sub_on_connect_tracks_pending_subscriptions():
    userdata = make_mqtt_userdata()
    client = make_mqtt_client()
    flags = SimpleNamespace(session_present=False)

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_connect(
        client, userdata, flags, 0
    )

    assert userdata.connected is True
    assert userdata.connect_in_progress is False
    assert userdata.pending_subs == {1, 2, 3}
    assert client.subscribe.call_count == 2
    assert client.unsubscribe.call_count == 1

    userdata.metricsConnect.assert_called_once()


def test_sub_on_connect_clears_previous_pending_subscriptions():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {10, 11, 12}

    client = make_mqtt_client()
    flags = SimpleNamespace(session_present=True)

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_connect(
        client, userdata, flags, 0
    )

    assert userdata.pending_subs == {1, 2, 3}


def test_sub_on_connect_failure_clears_pending_subscriptions():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {10, 11}

    client = make_mqtt_client()
    flags = SimpleNamespace(session_present=False)

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_connect(
        client, userdata, flags, 1
    )

    assert userdata.connect_in_progress is False
    assert userdata.pending_subs == set()
    assert userdata.connected is False

    client.subscribe.assert_not_called()
    client.unsubscribe.assert_not_called()


def test_sub_on_disconnect_clears_pending_subscriptions():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {1, 2, 3}
    userdata.connected = True

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_disconnect(
        None, userdata, None, 1
    )

    assert userdata.pending_subs == set()
    assert userdata.connected is False

    userdata.metricsDisconnect.assert_called_once()


def test_sub_on_subscribe_removes_pending_mid():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {1, 2, 3}
    client = make_mqtt_client()

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_subscribe(
        client, userdata, 2, [1]
    )

    assert userdata.pending_subs == {1, 3}


def test_sub_on_subscribe_removes_pending_mid_on_failure():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {1, 2, 3}
    client = make_mqtt_client()

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_subscribe(
        client, userdata, 2, [128]
    )

    assert userdata.pending_subs == {1, 3}


def test_sub_on_unsubscribe_removes_pending_mid():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {1, 2, 3}
    client = make_mqtt_client()

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_unsubscribe(
        client, userdata, 3, [1], None
    )

    assert userdata.pending_subs == {1, 2}


def test_sub_on_unsubscribe_removes_pending_mid_on_failure():
    userdata = make_mqtt_userdata()
    userdata.pending_subs = {1, 2, 3}
    client = make_mqtt_client()

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_unsubscribe(
        client, userdata, 3, [128], None
    )

    assert userdata.pending_subs == {1, 2}


def test_sub_on_connect_does_not_track_failed_subscribe():
    userdata = make_mqtt_userdata()
    client = make_mqtt_client()

    client.subscribe.side_effect = [
        (paho.mqtt.client.MQTT_ERR_NO_CONN, 1),
        (paho.mqtt.client.MQTT_ERR_SUCCESS, 2)
    ]

    flags = SimpleNamespace(session_present=False)

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_connect(
        client, userdata, flags, 0
    )

    assert 1 not in userdata.pending_subs
    assert 2 in userdata.pending_subs
    assert 3 in userdata.pending_subs


def test_sub_on_connect_does_not_track_failed_unsubscribe():
    userdata = make_mqtt_userdata()
    client = make_mqtt_client()

    client.unsubscribe.return_value = (
        paho.mqtt.client.MQTT_ERR_NO_CONN, 3
    )

    flags = SimpleNamespace(session_present=False)

    sarracenia.moth.mqtt.MQTT._MQTT__sub_on_connect(
        client, userdata, flags, 0
    )

    assert 1 in userdata.pending_subs
    assert 2 in userdata.pending_subs
    assert 3 not in userdata.pending_subs


def run_getCleanUp(**options):
    """Run getCleanUp with a fake client, return the connections it made to drop sessions."""
    subscriber = make_mqtt_userdata()
    subscriber._stop_requested = False
    subscriber.o['subscriptions'][0]['queue']['name'] = 'q_test'
    subscriber.o['subscriptions'][0]['broker'] = MagicMock()
    # the Moth constructor always fills in the class defaults, including 'no'.
    subscriber.o = {'dry_run': False, **sarracenia.moth.mqtt.default_options, **subscriber.o, **options}
    subscriber._MQTT__sslClientSetup = lambda client: 1883
    dropped = []

    def client_setup(client_id):
        client = MagicMock()

        def connect(host, port, clean_start, properties):
            dropped.append((client_id, clean_start, properties.SessionExpiryInterval))
            subscriber.connect_in_progress = False

        client.connect.side_effect = connect
        return client

    subscriber._MQTT__clientSetup = client_setup
    sarracenia.moth.mqtt.MQTT.getCleanUp(subscriber)
    return dropped


def test_getCleanUp_drops_session_of_each_instance_at_once():
    assert run_getCleanUp(instances=2) == [('q_test_i01', True, 0), ('q_test_i02', True, 0)]


def test_getCleanUp_dry_run_keeps_sessions():
    assert run_getCleanUp(instances=2, dry_run=True) == []
