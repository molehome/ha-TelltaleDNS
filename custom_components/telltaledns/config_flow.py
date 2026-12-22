"""Set up TelltaleDNS from the user interface."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol
from yarl import URL

from .api import (
    TelltaleAuthError,
    TelltaleClient,
    TelltaleError,
    TelltaleForbiddenError,
    normalise_url,
)
from .const import (
    CONF_ALLOW_CONTROL,
    CONF_BACKUP_URL,
    CONF_PAUSE_MINUTES,
    CONF_SERVICES,
    CONF_TOP_LISTS,
    DEFAULT_PAUSE_MINUTES,
    DOMAIN,
    LOGGER,
    MAX_PAUSE_MINUTES,
)
from .coordinator import TelltaleConfigEntry

EXAMPLE = {"example": "http://192.168.1.2:8053"}
URL_SELECTOR = TextSelector()
TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

CONNECTION_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): URL_SELECTOR,
        vol.Optional(CONF_BACKUP_URL): URL_SELECTOR,
        vol.Required(CONF_TOKEN): TOKEN_SELECTOR,
        vol.Required(CONF_VERIFY_SSL, default=True): BooleanSelector(),
    }
)
USER_SCHEMA = CONNECTION_SCHEMA.extend(
    {vol.Required(CONF_ALLOW_CONTROL, default=False): BooleanSelector()}
)


class ValidationError(Exception):
    """An error to show at a field."""

    def __init__(self, field: str, error: str) -> None:
        """Remember the field and the translated error."""
        super().__init__(error)
        self.errors = {field: error}


async def _identify(
    hass: HomeAssistant, data: Mapping[str, Any], allow_control: bool
) -> str:
    """Check a connection. Return what identifies the node or cluster."""

    def client(url: str) -> TelltaleClient:
        session = async_get_clientsession(hass, verify_ssl=data[CONF_VERIFY_SSL])
        return TelltaleClient(session, [url], data[CONF_TOKEN])

    first = client(data[CONF_URL])
    try:
        me = await first.me()
        info = await first.info()
        await first.summary()
    except TelltaleAuthError as err:
        raise ValidationError(CONF_TOKEN, "invalid_auth") from err
    except TelltaleForbiddenError as err:
        raise ValidationError(CONF_TOKEN, "missing_permission") from err
    except TelltaleError as err:
        LOGGER.debug("Can't connect: %s", err)
        raise ValidationError(CONF_URL, "cannot_connect") from err
    if allow_control and me.get("role") == "viewer":
        raise ValidationError(
            CONF_ALLOW_CONTROL if CONF_ALLOW_CONTROL in data else CONF_TOKEN,
            "read_only_token",
        )

    cluster_id = (info.get("cluster") or {}).get("clusterId")
    if backup := data.get(CONF_BACKUP_URL):
        try:
            other = await client(backup).info()
        except TelltaleError as err:
            raise ValidationError(CONF_BACKUP_URL, "cannot_connect") from err
        if not cluster_id or (
            (other.get("cluster") or {}).get("clusterId") != cluster_id
        ):
            raise ValidationError(CONF_BACKUP_URL, "different_cluster")
    if cluster_id:
        return cluster_id
    url = URL(data[CONF_URL])
    return f"{url.host}:{url.port}"


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    """Tidy the addresses and the token."""
    data = {**user_input, CONF_TOKEN: user_input[CONF_TOKEN].strip()}
    for key in (CONF_URL, CONF_BACKUP_URL):
        if not (data.get(key) or "").strip():
            data.pop(key, None)
            continue
        try:
            data[key] = normalise_url(data[key])
        except ValueError as err:
            raise ValidationError(key, "invalid_url") from err
    if CONF_URL not in data:
        raise ValidationError(CONF_URL, "invalid_url")
    return data


class TelltaleConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handles setup, a new token and a changed address."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(entry: TelltaleConfigEntry) -> TelltaleOptionsFlow:
        """Return the options flow."""
        return TelltaleOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address and token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                data = _clean(user_input)
                unique_id = await _identify(self.hass, data, data[CONF_ALLOW_CONTROL])
            except ValidationError as err:
                errors = err.errors
            else:
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                allow_control = data.pop(CONF_ALLOW_CONTROL)
                return self.async_create_entry(
                    title="TelltaleDNS",
                    data=data,
                    options={CONF_ALLOW_CONTROL: allow_control},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
            description_placeholders=EXAMPLE,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or token."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                data = _clean(user_input)
                unique_id = await _identify(
                    self.hass, data, entry.options.get(CONF_ALLOW_CONTROL, False)
                )
            except ValidationError as err:
                errors = err.errors
            else:
                # The ID changes when a node moves or joins a cluster. That's fine,
                # unless it's now the same as another entry.
                other = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, unique_id
                )
                if other and other.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                return self.async_update_reload_and_abort(
                    entry, unique_id=unique_id, data=data
                )
        # The stored token isn't sent back to the browser.
        known = {k: v for k, v in entry.data.items() if k != CONF_TOKEN}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                CONNECTION_SCHEMA, user_input or known
            ),
            errors=errors,
            description_placeholders=EXAMPLE,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The token stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            # Only the token is in question: a backup node may well be down.
            data = {**entry.data, CONF_TOKEN: token}
            data.pop(CONF_BACKUP_URL, None)
            try:
                await _identify(
                    self.hass, data, entry.options.get(CONF_ALLOW_CONTROL, False)
                )
            except ValidationError as err:
                errors = {"base": next(iter(err.errors.values()))}
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: token}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): TOKEN_SELECTOR}),
            errors=errors,
        )


class TelltaleOptionsFlow(OptionsFlowWithReload):
    """What Home Assistant may change, and which controls to show."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        entry: TelltaleConfigEntry = self.config_entry
        client = TelltaleClient(
            async_get_clientsession(self.hass, verify_ssl=entry.data[CONF_VERIFY_SSL]),
            [
                url
                for key in (CONF_URL, CONF_BACKUP_URL)
                if (url := entry.data.get(key))
            ],
            entry.data[CONF_TOKEN],
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                if (
                    user_input[CONF_ALLOW_CONTROL]
                    and (await client.me()).get("role") == "viewer"
                ):
                    errors[CONF_ALLOW_CONTROL] = "read_only_token"
            except TelltaleAuthError:
                errors["base"] = "invalid_auth"
            except TelltaleError:
                errors["base"] = "cannot_connect"
            if not errors:
                user_input[CONF_PAUSE_MINUTES] = int(user_input[CONF_PAUSE_MINUTES])
                return self.async_create_entry(data=user_input)

        chosen: list[str] = entry.options.get(CONF_SERVICES, [])
        try:
            names = {s["id"]: s["name"] for s in await client.services()}
        except TelltaleError:
            names = {}
        names = {**{i: i for i in chosen}, **names}
        schema = vol.Schema(
            {
                vol.Required(CONF_ALLOW_CONTROL, default=False): BooleanSelector(),
                vol.Required(
                    CONF_PAUSE_MINUTES, default=DEFAULT_PAUSE_MINUTES
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=MAX_PAUSE_MINUTES,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )
                ),
                vol.Optional(CONF_SERVICES, default=[]): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=i, label=name)
                            for i, name in sorted(
                                names.items(), key=lambda s: s[1].lower()
                            )
                        ],
                        multiple=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(CONF_TOP_LISTS, default=False): BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or entry.options
            ),
            errors=errors,
        )
