"""Support for XT cameras."""

from __future__ import annotations
import json
import functools
import time
from datetime import datetime
from typing import Any, Callable, cast
from webrtc_models import (
    RTCIceCandidateInit,
    RTCIceServer,
)
from tuya_device_handlers.definition.camera import (
    CameraDefinition,
    get_default_definition,
)
from homeassistant.components import ffmpeg
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback, HassJob, HassJobType
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.components.camera.const import (
    CameraEntityFeature,
    StreamType,
)
from homeassistant.components.camera.webrtc import (
    WebRTCSendMessage,
    WebRTCClientConfiguration,
)
from homeassistant.components.stream import Stream
from .multi_manager.multi_manager import (
    XTConfigEntry,
    MultiManager,
    XTDevice,
    XTDeviceManagerInterface,
)
from .const import (
    TUYA_DISCOVERY_NEW,
    XTDPCode,
    MESSAGE_SOURCE_TUYA_IOT,
    XTMultiManagerProperties,
    XTMultiManagerPostSetupCallbackPriority,
    LOGGER,  # noqa: F401
    XTDeviceWatcherCategory,
    XTWebRTCStreamQuality,
)
from .ha_tuya_integration.tuya_integration_imports import (
    TuyaCameraEntity,
    TuyaCameraEntityDescription,
)
from .entity import (
    XTEntity,
    XTEntityDescriptorManager,
)
from .multi_manager.shared.threading import XTEventLoopProtector

# All descriptions can be found here:
# https://developer.tuya.com/en/docs/iot/standarddescription?id=K9i5ql6waswzq
CAMERAS: dict[str, TuyaCameraEntityDescription] = {
    "jtmspro": TuyaCameraEntityDescription(key=""),
    "videolock": TuyaCameraEntityDescription(key=""),
    "sp": TuyaCameraEntityDescription(key=""),
    "sp_wnq": TuyaCameraEntityDescription(key=""),
}


def xt_get_default_definition(device: XTDevice) -> CameraDefinition:
    return get_default_definition(
        device=device,
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: XTConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Tuya cameras dynamically through Tuya discovery."""
    hass_data = entry.runtime_data
    this_platform = Platform.CAMERA

    if entry.runtime_data.multi_manager is None or hass_data.manager is None:
        return

    supported_descriptors, externally_managed_descriptors = cast(
        tuple[
            dict[str, TuyaCameraEntityDescription],
            dict[str, TuyaCameraEntityDescription],
        ],
        XTEntityDescriptorManager.get_platform_descriptors(
            CAMERAS,
            entry.runtime_data.multi_manager,
            TuyaCameraEntityDescription,
            this_platform,
        ),
    )

    @callback
    async def add_camera_devices(device_map) -> None:
        if hass_data.manager is None:
            return
        entities: list[XTCameraEntity] = []
        device_ids = [*device_map]
        for device_id in device_ids:
            if device := hass_data.manager.device_map.get(device_id):
                should_be_added = XTCameraEntity.should_entity_be_added(
                    hass, device, hass_data.manager, supported_descriptors
                )
                description = supported_descriptors.get(device.category)
                if description is None and should_be_added is True:
                    description = TuyaCameraEntityDescription(key="")
                if should_be_added is True and description is not None:
                    entity = XTCameraEntity(
                        device=device,
                        device_manager=hass_data.manager,
                        description=description,
                        definition=xt_get_default_definition(device=device),
                        hass=hass,
                        webrtc_config=None,
                        stream_quality=XTWebRTCStreamQuality.HIGH_QUALITY,
                    )
                    await entity.get_webrtc_config()
                    if entity.webrtc_configuration is None:
                        entity.disable_webrtc()
                    if (
                        entity.supports_webrtc() is False
                        and await entity.stream_source() is None
                    ):
                        # this device doesn't support webrtc or rtsp, skip it...
                        continue
                    entities.append(entity)
                    if entity.has_multiple_streams:
                        entities.append(
                            XTCameraEntity(
                                device=device,
                                device_manager=hass_data.manager,
                                description=description,
                                definition=xt_get_default_definition(device=device),
                                hass=hass,
                                webrtc_config=entity.webrtc_configuration,
                                stream_quality=XTWebRTCStreamQuality.LOW_QUALITY,
                                raw_webrtc_config=entity.raw_webrtc_config,
                            )
                        )

        async_add_entities(entities)

    @callback
    def async_discover_device(device_map, restrict_dpcode: str | None = None) -> None:
        """Discover and add a discovered Tuya camera."""
        if hass_data.manager is None:
            return None
        if restrict_dpcode is not None:
            return None
        hass_data.manager.add_post_setup_callback(
            XTMultiManagerPostSetupCallbackPriority.PRIORITY900,
            add_camera_devices,
            device_map,
        )

    async_discover_device([*hass_data.manager.device_map])

    entry.async_on_unload(
        async_dispatcher_connect(hass, TUYA_DISCOVERY_NEW, async_discover_device)
    )


# The cloud RTSPS token embedded in stream_source() expires after a few
# minutes while HA caches the source inside the Stream object, so reconnecting
# to an idle stream keeps retrying the dead URL in a 404 loop. A fresh source
# is allocated when a viewer reconnects to an idle stream and whenever a
# stream with active viewers becomes unavailable; a healthy stream is never
# touched, so battery cameras are not polled while idle.
STREAM_SOURCE_REFRESH_INTERVAL = 10


class XTCameraEntity(XTEntity, TuyaCameraEntity):
    """XT Camera Entity."""

    def __init__(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: TuyaCameraEntityDescription,
        definition: CameraDefinition,
        hass: HomeAssistant,
        webrtc_config: WebRTCClientConfiguration | None = None,
        stream_quality: XTWebRTCStreamQuality = XTWebRTCStreamQuality.HIGH_QUALITY,
        raw_webrtc_config: dict[str, Any] | None = None,
    ) -> None:
        """Init XT Camera."""
        super(XTCameraEntity, self).__init__(
            device=device,
            device_manager=device_manager,  # type: ignore
            description=description,
            definition=definition,
        )
        super(XTEntity, self).__init__(
            device=device,
            device_manager=device_manager,  # type: ignore
            description=description,
            definition=definition,
        )
        if stream_quality != XTWebRTCStreamQuality.HIGH_QUALITY:
            self._attr_unique_id = f"tuya.{device.id}_low"
        else:
            self._attr_unique_id = f"tuya.{device.id}_high"
        self.device = device
        self.device_manager = device_manager
        self.iot_manager: XTDeviceManagerInterface | None = None
        self._hass = hass
        self.hass = hass
        self.webrtc_configuration: WebRTCClientConfiguration | None = webrtc_config
        self.wait_for_candidates = None
        self.wait_for_candidates_session: str | None = None
        self.wait_for_resolution = None
        self.wait_for_resolution_session: str | None = None
        self.supports_2way_audio: bool = False
        self.has_multiple_streams: bool = False
        self.stream_quality = stream_quality
        self.raw_webrtc_config = raw_webrtc_config
        if iot_manager := device_manager.get_account_by_name(
            account_name=MESSAGE_SOURCE_TUYA_IOT
        ):
            self.iot_manager = iot_manager
        if self.iot_manager is None:
            self.disable_webrtc()
        device_manager.set_general_property(
            XTMultiManagerProperties.CAMERA_DEVICE_ID, device.id
        )
        self.read_raw_webrtc_config()
        # session ids handled by the Tuya IOT manager (everything else is
        # routed to a registered provider, e.g. go2rtc)
        self._tuya_sessions: set[str] = set()
        self._stream_refresh_unsub: Callable[[], None] | None = None
        self._last_viewer_request: float = 0
        self._attr_supported_features = CameraEntityFeature.STREAM

    @staticmethod
    def should_entity_be_added(
        hass: HomeAssistant,
        device: XTDevice,
        multi_manager: MultiManager,
        merged_categories: dict[str, TuyaCameraEntityDescription],
    ) -> bool:
        camera_status: list[XTDPCode] = [
            XTDPCode.RECORD_MODE,
            XTDPCode.IPC_WORK_MODE,
            XTDPCode.PHOTO_AGAIN,
            XTDPCode.MOVEMENT_DETECT_PIC,
            XTDPCode.VIDEO_REQUEST_REALTIME,
            XTDPCode.BASIC_NIGHTVISION,
        ]
        multi_manager.device_watcher.report_message(
            device.id,
            f"Statuses of device {device.name}: {device.status=}",
            XTDeviceWatcherCategory.PLATFORM_CAMERA,
            device,
        )
        for test_status in camera_status:
            if test_status in device.status:
                return True
        if device.category in merged_categories:
            return True
        return False

    def read_raw_webrtc_config(self):
        if self.raw_webrtc_config:
            if audio_attribute := cast(
                dict | None, self.raw_webrtc_config.get("audio_attributes")
            ):
                if call_mode := cast(list | None, audio_attribute.get("call_mode")):
                    if 2 in call_mode:
                        # Device supports 2 way audio
                        self.supports_2way_audio = True
            if not self.raw_webrtc_config.get("supports_webrtc", False):
                # Disable WebRTC in case we don't support it
                self.disable_webrtc()
            if skill_str := self.raw_webrtc_config.get("skill"):
                skill_dict: dict[str, Any] = json.loads(skill_str)
                video_list: list[dict[str, Any]] = skill_dict.get("videos", [])
                if len(video_list) > 1:
                    self.has_multiple_streams = True

    def disable_webrtc(self):
        self._supports_native_sync_webrtc = False
        self._supports_native_async_webrtc = False

    def supports_webrtc(self) -> bool:
        return StreamType.WEB_RTC in self.camera_capabilities.frontend_stream_types

    async def get_webrtc_config(self) -> None:
        if self.iot_manager is None:
            return None
        self.device_manager.device_watcher.report_message(
            self.device.id,
            "Getting WebRTC Config 1",
            XTDeviceWatcherCategory.PLATFORM_CAMERA,
            self.device,
        )
        return_tuple = await self.iot_manager.async_get_webrtc_ice_servers(
            self.device, "GO2RTC", self._hass
        )
        if return_tuple is None:
            return None
        ice_servers = return_tuple[0]
        self.raw_webrtc_config = return_tuple[1]
        self.device_manager.device_watcher.report_message(
            self.device.id,
            f"WebRTC Configuration: {ice_servers}, {self.raw_webrtc_config}",
            XTDeviceWatcherCategory.PLATFORM_CAMERA,
            self.device,
        )
        if ice_servers:
            self.webrtc_configuration = WebRTCClientConfiguration()
            ice_servers_dict: list[dict[str, str]] = json.loads(ice_servers)
            ice_list: list[RTCIceServer] = []
            for ice_server in ice_servers_dict:
                if url := ice_server.get("urls"):
                    credential = ice_server.get("credential")
                    username = ice_server.get("username")
                    ice_list.append(
                        RTCIceServer(urls=url, username=username, credential=credential)
                    )
            self.webrtc_configuration.configuration.ice_servers = ice_list
        self.read_raw_webrtc_config()

    async def async_handle_async_webrtc_offer(
        self, offer_sdp: str, session_id: str, send_message: WebRTCSendMessage
    ) -> None:
        if self.iot_manager is None or self.webrtc_configuration is None:
            # No Tuya WebRTC config (e.g. a videolock): delegate to a
            # registered provider (go2rtc) that can stream the RTSP source.
            return await super().async_handle_async_webrtc_offer(
                offer_sdp, session_id, send_message
            )
        if self.wait_for_candidates:
            self.wait_for_candidates()
        self.wait_for_candidates = async_call_later(
            self._hass,
            1,
            HassJob(
                functools.partial(self.send_closing_candidate, session_id, self.device),
                job_type=HassJobType.Callback,
                cancel_on_shutdown=True,
            ),
        )
        self.wait_for_candidates_session = session_id
        if self.has_multiple_streams:
            if self.wait_for_resolution:
                self.wait_for_resolution()
            self.wait_for_resolution = async_call_later(
                self._hass,
                5,
                HassJob(
                    functools.partial(
                        self.send_resolution_update,
                        session_id,
                        self.device,
                        self.stream_quality,
                    ),
                    job_type=HassJobType.Callback,
                    cancel_on_shutdown=True,
                ),
            )
            self.wait_for_resolution_session = session_id
        self._tuya_sessions.add(session_id)
        return await self.iot_manager.async_handle_async_webrtc_offer(
            offer_sdp,
            session_id,
            send_message,
            self.device,
            self._hass,
            self.stream_quality,
        )

    @callback
    def close_webrtc_session(self, session_id: str) -> None:
        """Close the session."""
        if self.wait_for_candidates and self.wait_for_candidates_session == session_id:
            self.wait_for_candidates()
            self.wait_for_candidates = None
            self.wait_for_candidates_session = None
        if self.wait_for_resolution and self.wait_for_resolution_session == session_id:
            self.wait_for_resolution()
            self.wait_for_resolution = None
            self.wait_for_resolution_session = None
        if session_id in self._tuya_sessions:
            self._tuya_sessions.discard(session_id)
            if self.iot_manager is None:
                return None
            self.iot_manager.on_webrtc_close_session(session_id, self.device)
            return None
        return super().close_webrtc_session(session_id)

    def send_closing_candidate(
        self, session_id: str, device: XTDevice, *_: Any
    ) -> None:
        if self.iot_manager is None:
            return None
        self.iot_manager.on_webrtc_candidate(
            session_id, RTCIceCandidateInit(candidate=""), device
        )

    def send_resolution_update(
        self, session_id: str, device: XTDevice, quality: XTWebRTCStreamQuality, *_: Any
    ) -> None:
        if self.iot_manager is None:
            return None
        self.iot_manager.set_webrtc_resolution(session_id, quality, device)

    async def async_on_webrtc_candidate(
        self, session_id: str, candidate: RTCIceCandidateInit
    ) -> None:
        """Handle a WebRTC candidate."""
        if self.iot_manager is not None and session_id in self._tuya_sessions:
            return await XTEventLoopProtector.execute_out_of_event_loop_and_return(
                self.iot_manager.async_on_webrtc_candidate,
                session_id,
                candidate,
                self.device,
                report_non_sense=False,
            )
        return await super().async_on_webrtc_candidate(session_id, candidate)

    @callback
    def _async_get_webrtc_client_configuration(self) -> WebRTCClientConfiguration:
        """Return the WebRTC client configuration adjustable per integration."""
        if self.iot_manager is None or self.webrtc_configuration is None:
            return super()._async_get_webrtc_client_configuration()
        return self.webrtc_configuration

    async def stream_source(self) -> str | None:
        """Return the source of the stream."""
        try:
            stream_source = await super().stream_source()
            self.device_manager.device_watcher.report_message(
                self.device.id,
                f"Source stream is {stream_source}",
                XTDeviceWatcherCategory.PLATFORM_CAMERA,
                self.device,
            )
            return stream_source
        except Exception as e:
            self.device_manager.device_watcher.report_message(
                self.device.id,
                f"Error getting stream source for device {self.device.id}: {e}",
                XTDeviceWatcherCategory.PLATFORM_CAMERA,
                self.device,
                True,
            )
            return None

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a still image from the stream source.

        Only fetches via RTSP if the stream was recently active (viewer
        connected within the last 120s). Otherwise returns None to avoid
        waking a sleeping battery-powered device for periodic snapshots.
        """
        if (
            self._last_viewer_request == 0
            or time.monotonic() - self._last_viewer_request > 120
        ):
            return None
        stream_source = await self.stream_source()
        if not stream_source:
            return None
        return await ffmpeg.async_get_image(
            self.hass,
            stream_source,
            width=width,
            height=height,
        )

    async def async_create_stream(self) -> Stream | None:
        """Create the stream and refresh its source when a viewer reconnects.

        The cloud RTSPS token in stream_source() expires after a few minutes
        while HA caches the source inside the Stream object, so reconnecting
        to an idle stream would keep retrying the dead URL.
        """
        had_stream = self.stream is not None
        stream = await super().async_create_stream()
        if stream is None:
            return None
        self._last_viewer_request = time.monotonic()
        if self._stream_refresh_unsub is None:
            self._schedule_stream_source_refresh()
        if had_stream and not stream.outputs():
            await self._refresh_stream_source(force=True)
        return stream

    def _schedule_stream_source_refresh(self) -> None:
        if self._stream_refresh_unsub is None:
            self._stream_refresh_unsub = async_call_later(
                hass=self._hass,
                delay=float(STREAM_SOURCE_REFRESH_INTERVAL),
                action=HassJob(
                    self._async_schedule_stream_source_refresh,
                    job_type=HassJobType.Coroutinefunction,
                    cancel_on_shutdown=True,
                ),
            )

    async def _async_schedule_stream_source_refresh(
        self, _now: datetime
    ) -> None:
        await self._refresh_stream_source(False)

    async def _refresh_stream_source(self, force: bool = False) -> None:
        self._stream_refresh_unsub = None
        stream = self.stream
        if stream is not None:
            if (
                self._last_viewer_request > 0
                and time.monotonic() - self._last_viewer_request > 120
            ):
                LOGGER.debug(
                    "XT camera %s: viewer timeout, stopping stream",
                    self.unique_id,
                )
                await self._async_stop_realtime_video()
                await stream.stop()
                self._last_viewer_request = 0
            elif force is True or (
                stream.outputs()
                and not stream.available
                and self._last_viewer_request > 0
                and time.monotonic() - self._last_viewer_request < 120
            ):
                source = await self.stream_source()
                if source and source != stream.source:
                    LOGGER.debug(
                        "XT camera %s: refresh source: old=%r new=%r",
                        self.unique_id,
                        stream.source,
                        source,
                    )
                    stream.update_source(source)
        self._schedule_stream_source_refresh()

    async def _async_stop_realtime_video(self) -> None:
        """Tell the device to stop streaming so it can go back to sleep."""
        try:
            result = await self._hass.async_add_executor_job(
                self.device_manager.send_commands,
                self.device.id,
                [{"code": XTDPCode.VIDEO_REQUEST_REALTIME, "value": False}],
            )
            LOGGER.info(
                "XT camera %s: stopping realtime video (result=%s)",
                self.device.id,
                result,
            )
        except Exception as err:
            LOGGER.warning(
                "XT camera %s: failed to stop realtime video: %s",
                self.device.id,
                err,
            )

    @callback
    async def async_will_remove_from_hass(self) -> None:
        if self._stream_refresh_unsub is not None:
            self._stream_refresh_unsub()
            self._stream_refresh_unsub = None
        self._tuya_sessions.clear()
        await super().async_will_remove_from_hass()
