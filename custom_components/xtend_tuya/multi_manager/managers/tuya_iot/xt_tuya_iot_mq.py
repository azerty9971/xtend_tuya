from __future__ import annotations

import time
from typing import Any
from paho.mqtt import client as mqtt
from paho.mqtt.reasoncodes import (
    ReasonCode as mqtt_ReasonCode,
)
from paho.mqtt.properties import (
    Properties as mqtt_Properties,
)
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
)
from ....lib.tuya_iot import (
    TuyaOpenMQ,
)
from ....lib.tuya_iot.openmq import (
    TuyaMQConfig,
)
from .xt_tuya_iot_openapi import (
    XTIOTOpenAPI,
)
import custom_components.xtend_tuya.multi_manager.managers.tuya_iot.xt_tuya_iot_manager as man
import custom_components.xtend_tuya.multi_manager.managers.tuya_iot.ipc.xt_tuya_iot_ipc_manager as ipc_man
from ....const import (
    LOGGER,
    DOMAIN,
    XTDeviceWatcherCategory,
    XTDeviceWatcherSpecialDevice,
)


# Rejected logins in a row, each with new credentials, before giving up on a queue
MAX_REJECTED_LOGINS = 3


class XTIOTTuyaMQConfig(TuyaMQConfig):
    pass


class XTIOTOpenMQ(TuyaOpenMQ):
    def __init__(
        self,
        api: XTIOTOpenAPI,
        manager: man.XTIOTDeviceManager | ipc_man.XTIOTIPCManager | None = None,
        class_id: str = "IOT",
        topics: str = "device",
        link_id: str | None = None,
    ) -> None:
        super().__init__(
            api=api,
            class_id=class_id,
            topics=topics,
            link_id=link_id,
        )
        self.manager = manager
        self._rejected_logins = 0

    def _on_connect(
        self,
        mqttc: mqtt.Client,
        user_data: Any,
        flags,
        rc: mqtt_ReasonCode,
        properties: mqtt_Properties | None = None,
    ):
        if rc == 0:
            self._rejected_logins = 0
            for key, value in self.mq_config.source_topic.items():
                error, mid = mqttc.subscribe(value)
                if self.manager is not None and error:
                    self.manager.multi_manager.device_watcher.report_message(
                        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
                        f"[IOT] Subscribed to topic: {value=} => {error=} {mid=}",
                        XTDeviceWatcherCategory.MQTT,
                    )
        elif rc == 135:  # Not authorized
            mq_config: TuyaMQConfig = user_data["mqConfig"]
            if mq_config.marked_invalid:
                # paho reconnected on its own with credentials already counted
                return
            self._rejected_logins += 1
            if self._rejected_logins < MAX_REJECTED_LOGINS:
                # Credentials can be refused right after a network outage, run()
                # fetches new ones when they are marked invalid
                mq_config.mark_invalid()
                LOGGER.warning(
                    f"[{self.class_id} MQTT] connect failed with rc={rc}, retrying with new credentials"
                )
                return
            LOGGER.error(
                f"[{self.class_id} MQTT] connect failed with rc={rc}, killing this MQTT queue"
            )
            self.stop()
            if self.manager and self.manager.multi_manager:
                self.manager.multi_manager.raise_issue(
                    is_fixable=False,
                    severity=IssueSeverity.ERROR,
                    translation_key="tuya_iot_mqtt_failed_login",
                    translation_placeholders={
                        "name": DOMAIN,
                        "config_entry_id": self.manager.multi_manager.config_entry.title
                        or "Config entry not found",
                    },
                    learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/renew_cloud_credentials.md",
                )
        else:
            LOGGER.error(f"[{self.class_id} MQTT] connect failed with rc={rc}")

    def run(self):
        """Keep reconnecting forever.

        The base implementation gives up after 10 failed attempts and kills the
        MQTT thread; once it is dead, no MQTT traffic (offers, answers, session
        disconnects) gets through until Home Assistant is restarted.
        """
        backoff_seconds = 1
        retry_amount = 0
        while not self._stop_event.is_set():
            try:
                self._run_mqtt()
                if retry_amount > 0:
                    LOGGER.warning(
                        f"[{self.class_id} MQTT] reconnected after {retry_amount} failed attempt(s)"
                    )
                backoff_seconds = 1
                retry_amount = 0
                time.sleep(1)
            except Exception as e:
                retry_amount += 1
                LOGGER.warning(
                    f"[{self.class_id} MQTT] connection attempt failed (retry {retry_amount}, next in {backoff_seconds}s): {e}"
                )
                time.sleep(backoff_seconds)
                backoff_seconds = min(backoff_seconds * 2, 60)
