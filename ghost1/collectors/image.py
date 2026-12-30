"""Image load, EXIF, hashes, reverse-search URLs, optional faces and GPS."""

from __future__ import annotations

import asyncio
import hashlib
import io
from typing import Any

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

GOOGLE_MATCH_CAP = 10
EXIF_TAGS = {
    "Image Make": "camera_make",
    "Image Model": "camera_model",
    "Image DateTime": "datetime",
    "EXIF DateTimeOriginal": "datetime_original",
    "EXIF ExposureTime": "exposure",
    "EXIF FNumber": "f_number",
    "EXIF ISOSpeedRatings": "iso",
    "EXIF FocalLength": "focal_length",
    "EXIF LensModel": "lens",
    "Image Software": "software",
    "Image ImageWidth": "width",
    "Image ImageLength": "height",
    "GPS GPSLatitudeRef": "gps_lat_ref",
    "GPS GPSLatitude": "gps_lat",
    "GPS GPSLongitudeRef": "gps_lon_ref",
    "GPS GPSLongitude": "gps_lon",
    "GPS GPSAltitude": "gps_altitude",
}


def _section(result: Any) -> dict[str, Any]:
    if isinstance(result, Exception):
        return {"error": str(result)}
    return result


def _dms_to_decimal(dms: Any, ref: str) -> float:
    degrees = float(dms[0].num) / float(dms[0].den)
    minutes = float(dms[1].num) / float(dms[1].den)
    seconds = float(dms[2].num) / float(dms[2].den)
    decimal = degrees + minutes / 60 + seconds / 3600
    if ref in ("S", "W"):
        decimal = -decimal
    return decimal


class ImageCollector:
    name = "image"
    experimental = False

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "image") -> dict[str, Any]:
        del input_type
        image_data = await self._load(target)
        if not image_data:
            return {"error": f"Could not load image from {target}"}
        results = await asyncio.gather(
            self._exif(image_data),
            self._reverse_search(target),
            self._faces(image_data),
            self._geolocation(image_data),
            return_exceptions=True,
        )
        keys = ("exif", "reverse_search", "faces", "geolocation")
        data: dict[str, Any] = {"source": target}
        for key, result in zip(keys, results):
            data[key] = _section(result)
        data["hashes"] = {
            "md5": hashlib.md5(image_data).hexdigest(),
            "sha256": hashlib.sha256(image_data).hexdigest(),
        }
        return data

    async def _load(self, target: str) -> bytes | None:
        if target.startswith(("http://", "https://")):
            try:
                response = await self.ports.http.get(target)
                if response.status == 200:
                    return response.body
            except Exception:
                return None
            return None
        return self.ports.filesystem.read_bytes(target)

    async def _exif(self, image_data: bytes) -> dict[str, Any]:
        try:
            import exifread

            tags = exifread.process_file(io.BytesIO(image_data), details=False)
            exif: dict[str, Any] = {}
            for tag, name in EXIF_TAGS.items():
                if tag in tags:
                    exif[name] = str(tags[tag])
            exif["all_tags"] = {str(key): str(value) for key, value in tags.items() if key != "JPEGThumbnail"}
            return exif
        except ImportError:
            try:
                from PIL import Image
                from PIL.ExifTags import TAGS

                image = Image.open(io.BytesIO(image_data))
                raw = image._getexif()
                if raw:
                    return {
                        TAGS.get(key, key): str(value)
                        for key, value in raw.items()
                        if isinstance(value, (str, int, float))
                    }
                return {"note": "No EXIF data found"}
            except Exception as exc:
                return {"error": str(exc)}

    async def _reverse_search(self, target: str) -> dict[str, Any]:
        results: dict[str, Any] = {"engines": []}
        keyed = self.config.has_api_key("google_api_key") and self.config.has_api_key("google_cx")
        if keyed and target.startswith("http"):
            try:
                url = (
                    "https://www.googleapis.com/customsearch/v1"
                    f"?key={self.config.google_api_key}"
                    f"&cx={self.config.google_cx}"
                    "&searchType=image"
                    f"&q=image:{target}"
                )
                response = await self.ports.http.get(url)
                if response.status == 200:
                    payload = response.json() or {}
                    items = payload.get("items", [])
                    results["engines"].append(
                        {
                            "engine": "Google",
                            "matches": [
                                {"title": item["title"], "url": item["link"]} for item in items[:GOOGLE_MATCH_CAP]
                            ],
                        }
                    )
            except Exception as exc:
                results["engines"].append({"engine": "Google", "error": str(exc)})
        if target.startswith("http"):
            results["manual_search_urls"] = {
                "google": f"https://lens.google.com/uploadbyurl?url={target}",
                "yandex": f"https://yandex.com/images/search?rpt=imageview&url={target}",
                "tineye": f"https://tineye.com/search?url={target}",
                "bing": f"https://www.bing.com/images/search?view=detailv2&iss=SBI&q=imgurl:{target}",
            }
        return results

    async def _faces(self, image_data: bytes) -> dict[str, Any]:
        try:
            import face_recognition
            import numpy as np
            from PIL import Image

            image = Image.open(io.BytesIO(image_data))
            array = np.array(image)
            locations = face_recognition.face_locations(array)
            encodings = face_recognition.face_encodings(array, locations)
            faces = []
            for index, (location, encoding) in enumerate(zip(locations, encodings)):
                top, right, bottom, left = location
                faces.append(
                    {
                        "id": index,
                        "bounding_box": {"top": top, "right": right, "bottom": bottom, "left": left},
                        "encoding_hash": hashlib.md5(encoding.tobytes()).hexdigest(),
                    }
                )
            return {"face_count": len(faces), "faces": faces}
        except ImportError:
            return {"note": "face_recognition not installed", "face_count": None}
        except Exception as exc:
            return {"error": str(exc)}

    async def _geolocation(self, image_data: bytes) -> dict[str, Any]:
        try:
            import exifread

            tags = exifread.process_file(io.BytesIO(image_data))
            lat = tags.get("GPS GPSLatitude")
            lat_ref = tags.get("GPS GPSLatitudeRef")
            lon = tags.get("GPS GPSLongitude")
            lon_ref = tags.get("GPS GPSLongitudeRef")
            if not all([lat, lat_ref, lon, lon_ref]):
                return {"found": False, "note": "No GPS data in image"}
            latitude = _dms_to_decimal(lat.values, str(lat_ref))
            longitude = _dms_to_decimal(lon.values, str(lon_ref))
            result: dict[str, Any] = {"found": True, "latitude": latitude, "longitude": longitude}
            try:
                place = self.ports.geocode.reverse(latitude, longitude)
                if place:
                    result["address"] = place.get("address")
                    result["raw"] = place.get("raw", {})
            except Exception:
                pass
            return result
        except Exception as exc:
            return {"found": False, "error": str(exc)}
