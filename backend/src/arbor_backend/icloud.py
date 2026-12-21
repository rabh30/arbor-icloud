"""The only module that talks to icloudpd's library (pyicloud_ipd).

Everything else in Arbor works with the plain types defined here, so when icloudpd changes (it
does, whenever Apple changes its sign-in), the fix stays in this file. Pinned to icloudpd v1.36.2.

Nothing here stores download URLs: Apple's links expire, so they are fetched again right before
each download (a later phase).
"""

from __future__ import annotations

import http.cookiejar
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from icloudpd.authentication import request_2fa, request_2sa
from pyicloud_ipd.asset_version import AssetVersion
from pyicloud_ipd.base import PyiCloudService
from pyicloud_ipd.exceptions import (
    PyiCloudAPIResponseException,
    PyiCloudFailedLoginException,
    PyiCloudFailedMFAException,
)
from pyicloud_ipd.item_type import AssetItemType
from pyicloud_ipd.services.photos import PhotoAlbum, PhotoAsset, PhotoLibrary, download_asset
from pyicloud_ipd.version_size import AssetVersionSize, LivePhotoVersionSize

log = logging.getLogger("arbor.icloud")


class SignInError(Exception):
    """Apple refused the sign-in, or a code is needed and nobody is there to type it."""


class ICloudError(Exception):
    """iCloud answered, but not with what we asked for (outage, Advanced Data Protection, ...)."""


@dataclass(frozen=True)
class Resource:
    kind: str  # original | alternative | edited | live
    size: int
    file_type: str  # Apple's type id, e.g. public.heic
    checksum: str  # Apple's fileChecksum; its format is undocumented, kept for comparison only


@dataclass(frozen=True)
class RemoteAsset:
    id: str  # CPLMaster record name: the original file, stable across edits
    asset_id: str  # CPLAsset record name: this item in the library
    filename: str
    kind: str  # photo | video
    created_utc: str | None
    added_utc: str | None
    width: int | None
    height: int | None
    is_screenshot: bool
    is_favorite: bool
    resources: tuple[Resource, ...]


@dataclass(frozen=True)
class AlbumInfo:
    id: str
    path: str  # "Trips/Goa Trip - April 2023" for an album inside a folder


# What we keep of each item. Medium sizes and thumbnails are ignored on purpose.
_KEPT = (
    (AssetVersionSize.ORIGINAL, "original"),
    (AssetVersionSize.ALTERNATIVE, "alternative"),  # e.g. the RAW of a RAW+JPEG pair
    (LivePhotoVersionSize.ORIGINAL, "live"),  # the moving part of a Live Photo
)


def _field(record: dict[str, Any], name: str) -> Any:
    return (record.get("fields", {}).get(name) or {}).get("value")


def _parts(asset: PhotoAsset) -> list[tuple[Resource, str]]:
    """The parts Arbor keeps of one item, each with its (short-lived) download link."""
    asset_record: dict[str, Any] = asset._asset_record  # noqa: SLF001 - adapter boundary
    try:
        versions: dict[Any, AssetVersion] = asset.versions
    except (KeyError, ValueError) as error:
        log.warning("Item %s has unreadable versions: %s", asset.id, error)
        versions = {}

    parts = [
        (Resource(kind, v.size, v.type, v.checksum), v.url)
        for key, kind in _KEPT
        if (v := versions.get(key)) is not None
    ]
    # An edit lives on the CPLAsset record; the master may carry a full-size JPEG of its own.
    edited = versions.get(AssetVersionSize.ADJUSTED)
    if edited is not None and "resJPEGFullRes" in asset_record.get("fields", {}):
        parts.append((Resource("edited", edited.size, edited.type, edited.checksum), edited.url))
    return parts


def to_remote_asset_with_links(asset: PhotoAsset) -> tuple[RemoteAsset, dict[str, str]]:
    parts = _parts(asset)
    return _remote_asset(asset, tuple(r for r, _ in parts)), {r.kind: url for r, url in parts}


def to_remote_asset(asset: PhotoAsset) -> RemoteAsset:
    """Turn icloudpd's record wrapper into Arbor's plain type."""
    return _remote_asset(asset, tuple(r for r, _ in _parts(asset)))


def _remote_asset(asset: PhotoAsset, resources: tuple[Resource, ...]) -> RemoteAsset:
    asset_record: dict[str, Any] = asset._asset_record  # noqa: SLF001 - adapter boundary

    try:
        width, height = asset.dimensions
    except (KeyError, TypeError):
        width = height = None
    try:
        added = asset.added_date.isoformat()
    except (KeyError, TypeError, ValueError):
        added = None

    return RemoteAsset(
        id=asset.id,
        asset_id=str(asset_record.get("recordName", "")),
        filename=asset.calculate_filename() or asset.filename,
        kind="video" if asset.item_type == AssetItemType.MOVIE else "photo",
        created_utc=asset.asset_date.isoformat() if asset.has_asset_date else None,
        added_utc=added,
        width=width,
        height=height,
        is_screenshot=asset.is_screenshot,
        is_favorite=_field(asset_record, "isFavorite") == 1,
        resources=resources,
    )


class Library:
    """One iCloud Photos library (normally PrimarySync, the personal one)."""

    def __init__(self, library: PhotoLibrary) -> None:
        self._lib = library

    def iter_all(self) -> Iterator[RemoteAsset]:
        for asset in self._lib.all:
            yield to_remote_asset(asset)

    def iter_downloadable(self) -> Iterator[tuple[RemoteAsset, dict[str, str]]]:
        """Every item with fresh download links. Apple's links expire, so the downloader uses
        each page's links right away instead of storing them."""
        for asset in self._lib.all:
            yield to_remote_asset_with_links(asset)

    def open(self, url: str, start: int = 0) -> Any:
        """GET one file from Apple, from byte `start` (for resuming). Returns a streaming response."""
        return download_asset(self._lib.session, url, start)

    def user_albums(self) -> list[AlbumInfo]:
        return [AlbumInfo(record["recordName"], album_path) for album_path, record in self._lib._fetch_folders()]  # noqa: SLF001

    def iter_album_member_ids(self, album: AlbumInfo) -> Iterator[str]:
        # Same query icloudpd builds in PhotoLibrary.albums, made per album so that a user album
        # named like a smart album ("Favorites") cannot hide behind it.
        query_filter = [
            {"fieldName": "parentId", "comparator": "EQUALS", "fieldValue": {"type": "STRING", "value": album.id}}
        ]
        photo_album = PhotoAlbum(
            self._lib.params,
            self._lib.session,
            self._lib.service_endpoint,
            album.path,
            "CPLContainerRelationLiveByAssetDate",
            f"CPLContainerRelationNotDeletedByAssetDate:{album.id}",
            query_filter,
            zone_id=self._lib.zone_id,
        )
        for asset in photo_album:
            yield asset.id

    def smart_counts(self) -> dict[str, int | None]:
        """Item counts of Apple's own collections (Videos, Favorites, Hidden, Recently Deleted...)."""
        counts: dict[str, int | None] = {}
        albums: dict[str, PhotoAlbum] = {name: PhotoAlbum(
            self._lib.params, self._lib.session, self._lib.service_endpoint, name, zone_id=self._lib.zone_id, **props
        ) for name, props in PhotoLibrary.SMART_FOLDERS.items()}  # type: ignore[arg-type]
        albums["Recently Deleted"] = self._lib.recently_deleted
        for name, album in albums.items():
            try:
                counts[name] = len(album)
            except (PyiCloudAPIResponseException, KeyError, IndexError, ValueError) as error:
                log.warning("Could not count %s: %s", name, error)
                counts[name] = None
        try:
            counts["Library"] = len(self._lib.all)
        except (PyiCloudAPIResponseException, KeyError, IndexError, ValueError) as error:
            log.warning("Could not count the library: %s", error)
            counts["Library"] = None
        return counts


class ICloud:
    """A signed-in Apple Account. Session cookies live in Arbor's own session folder."""

    def __init__(self, apple_id: str, session_dir: Path, domain: str = "com") -> None:
        self.apple_id = apple_id
        self._session_dir = session_dir
        self._domain = domain
        self._service: PyiCloudService | None = None

    def sign_in(
        self,
        password_provider: Callable[[], str | None],
        interactive: bool,
        adp_web_access: bool = False,
    ) -> None:
        """Reuse the saved session if Apple still accepts it, else sign in with the password.

        When Apple asks for a two-factor code, the code is typed in the terminal (interactive) or
        the sign-in stops with SignInError (non-interactive runs must never hang waiting).
        """
        asked = {"password": False, "given": False}

        def provider() -> str | None:
            asked["password"] = True
            password = password_provider()
            asked["given"] = bool(password)
            return password

        try:
            service = PyiCloudService(self._domain, self.apple_id, provider, cookie_directory=str(self._session_dir))
        except PyiCloudFailedLoginException as error:
            if asked["password"] and not asked["given"]:
                raise SignInError("You're not signed in, or Apple's sign-in has expired. Sign in again.") from error
            raise SignInError(str(error)) from error
        except PyiCloudAPIResponseException as error:
            raise SignInError(f"Apple's sign-in service answered with an error: {error}") from error

        try:
            # Apple asks for a code after a password sign-in. A saved session it has just accepted
            # (including one made with a passkey in Apple's own sign-in page) needs none, unless
            # Apple says so itself (hsaChallengeRequired).
            needs_code = asked["password"] or bool(service.data.get("hsaChallengeRequired"))
            if needs_code and service.requires_2fa:
                if not interactive:
                    raise SignInError("Apple wants a two-factor code. Sign in again in Arbor.")
                request_2fa(service, log, True)
            elif needs_code and service.requires_2sa:
                if not interactive:
                    raise SignInError("Apple wants a verification code. Sign in again in Arbor.")
                request_2sa(service, log)
            if adp_web_access:
                service.request_pcs_consent("photos")
        except PyiCloudFailedMFAException as error:
            raise SignInError(str(error)) from error
        self._service = service

    def start_password_sign_in(self, password: str) -> "PendingSignIn":
        """Sign in with a password; the caller then handles any code Apple asks for (see
        PendingSignIn). If the saved session is still good, Apple isn't asked at all."""
        try:
            service = PyiCloudService(self._domain, self.apple_id, lambda: password, cookie_directory=str(self._session_dir))
        except PyiCloudFailedLoginException as error:
            raise SignInError("Apple didn't accept that email and password.") from error
        except PyiCloudAPIResponseException as error:
            raise SignInError(f"Apple's sign-in service answered with an error: {error}") from error
        return PendingSignIn(self, service)

    def adopt_web_session(self, cookies: list[dict[str, Any]], adp_web_access: bool = False) -> None:
        """Use the sign-in made in Apple's own iCloud page (e.g. with a passkey): store its
        cookies where icloudpd keeps its session, then let Apple confirm they work."""
        jar_path, session_path = write_web_session(self._session_dir, self.apple_id, cookies)
        try:
            self.sign_in(lambda: None, False, adp_web_access)
        except SignInError:
            jar_path.unlink(missing_ok=True)
            session_path.unlink(missing_ok=True)
            raise SignInError(
                "Apple didn't accept the sign-in from its page. Try again, or sign in with your password."
            ) from None

    def _adopt(self, service: PyiCloudService) -> None:
        self._service = service

    @property
    def is_trusted(self) -> bool:
        return bool(self._service and self._service.is_trusted_session)

    def library_names(self) -> list[str]:
        photos = self._require().photos
        return sorted(set(photos.private_libraries) | set(photos.shared_libraries))

    def library(self, name: str = "PrimarySync") -> Library:
        photos = self._require().photos
        try:
            if name == "PrimarySync" or not name:
                lib: PhotoLibrary = photos
            elif name in photos.private_libraries:
                lib = photos.private_libraries[name]
            elif name in photos.shared_libraries:
                lib = photos.shared_libraries[name]
            else:
                raise ICloudError(f"No library called {name!r}. Try `arbor libraries`.")
            lib.ensure_indexing_checked()
        except PyiCloudAPIResponseException as error:
            raise ICloudError(
                f"iCloud Photos refused the request: {error}. If Advanced Data Protection is on, "
                "sign in again with `arbor login --adp`."
            ) from error
        return Library(lib)

    def _require(self) -> PyiCloudService:
        if self._service is None:
            raise SignInError("Not signed in")
        return self._service


class PendingSignIn:
    """A password sign-in Apple has accepted, possibly waiting for a code. Mirrors what
    icloudpd's request_2fa/request_2sa do in a terminal, one step at a time, for the app."""

    def __init__(self, account: ICloud, service: PyiCloudService) -> None:
        self._account = account
        self._service = service
        self._sms_phone: int | None = None
        self._devices_2sa: list[dict[str, Any]] = []

    @property
    def needs(self) -> str | None:
        """'2fa' (code on a trusted device or by text), '2sa' (older two-step) or None."""
        if self._service.requires_2fa:
            return "2fa"
        if self._service.requires_2sa:
            return "2sa"
        return None

    def phones(self) -> list[dict[str, Any]]:
        try:
            return [{"id": p.id, "number": p.obfuscated_number} for p in self._service.get_trusted_phone_numbers()]
        except (PyiCloudAPIResponseException, KeyError, ValueError) as error:
            log.warning("Could not list trusted phone numbers: %s", error)
            return []

    def security_key_challenge(self) -> dict[str, Any] | None:
        try:
            return self._service.get_security_key_challenge()
        except PyiCloudAPIResponseException:
            return None

    def confirm_security_key(self, challenge: dict[str, Any]) -> bool:
        return bool(self._service.confirm_security_key(challenge))

    def push_to_devices(self) -> bool:
        """Ask Apple to show a code on the account's Apple devices."""
        try:
            return bool(self._service.trigger_push_notification())
        except PyiCloudAPIResponseException:
            return False

    def send_sms(self, phone_id: int) -> bool:
        self._sms_phone = phone_id
        return bool(self._service.send_2fa_code_sms(phone_id))

    def devices_2sa(self) -> list[str]:
        self._devices_2sa = list(self._service.trusted_devices)
        return [d.get("deviceName") or f"Text to {d.get('phoneNumber', 'your phone')}" for d in self._devices_2sa]

    def send_2sa(self, index: int) -> bool:
        return bool(self._service.send_verification_code(self._devices_2sa[index]))

    def check_code(self, code: str, device_index_2sa: int | None = None) -> bool:
        try:
            if device_index_2sa is not None:
                return bool(self._service.validate_verification_code(self._devices_2sa[device_index_2sa], code))
            if self._sms_phone is not None:
                return bool(self._service.validate_2fa_code_sms(self._sms_phone, code))
            return bool(self._service.validate_2fa_code(code))
        except PyiCloudAPIResponseException as error:
            log.info("Code not accepted: %s", error)
            return False

    def finish(self, adp_web_access: bool) -> bool:
        if adp_web_access:
            self._service.request_pcs_consent("photos")
        self._account._adopt(self._service)  # noqa: SLF001
        return bool(self._service.is_trusted_session)


def _session_file_stem(apple_id: str) -> str:
    # The same name icloudpd uses for an account's cookie and session files.
    return "".join(c for c in apple_id if re.match(r"\w", c))


def write_web_session(session_dir: Path, apple_id: str, cookies: list[dict[str, Any]]) -> tuple[Path, Path]:
    """Store cookies from Apple's iCloud web sign-in in icloudpd's cookie file, and mark the
    session so icloudpd checks it with Apple (instead of asking for a password).

    Each cookie: {name, value, domain, path, secure, http_only, expires (unix time or None)}.
    Only Apple's own domains are kept."""
    session_dir.mkdir(parents=True, exist_ok=True)
    stem = _session_file_stem(apple_id)
    jar_path, session_path = session_dir / stem, session_dir / f"{stem}.session"
    jar = http.cookiejar.LWPCookieJar(filename=str(jar_path))
    kept = 0
    for c in cookies:
        domain = str(c.get("domain") or "").strip()
        bare = domain.lstrip(".").lower()
        if not bare or not (bare == "apple.com" or bare.endswith((".apple.com", "icloud.com"))):
            continue
        expires = c.get("expires")
        jar.set_cookie(http.cookiejar.Cookie(
            version=0, name=str(c["name"]), value=str(c.get("value", "")), port=None, port_specified=False,
            domain=domain, domain_specified=domain.startswith("."), domain_initial_dot=domain.startswith("."),
            path=str(c.get("path") or "/"), path_specified=True, secure=bool(c.get("secure")),
            expires=int(expires) if expires else None, discard=not expires, comment=None, comment_url=None,
            rest={"HttpOnly": ""} if c.get("http_only") else {}, rfc2109=False,
        ))
        kept += 1
    if not kept:
        raise SignInError("Apple's page didn't finish signing in. Try again.")
    jar.save(ignore_discard=True, ignore_expires=True)

    data: dict[str, Any] = {}
    if session_path.exists():
        try:
            data = json.loads(session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    # Any value makes icloudpd validate the cookies first; the real token is in the cookies.
    data["session_token"] = "web-sign-in"
    session_path.write_text(json.dumps(data), encoding="utf-8")
    return jar_path, session_path
