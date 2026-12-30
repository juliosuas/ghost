# Image collector

The image collector loads one local file path or `http`/`https` URL. If the bytes cannot be read, findings are `{"error": "..."}`.

On a successful load it extracts EXIF with `exifread`, or Pillow when `exifread` is missing. It records MD5 and SHA-256 hashes of the image bytes. Reverse-image results include manual search URLs when the target is already a URL, and Google Custom Search matches when `GOOGLE_API_KEY` and `GOOGLE_CX` are set and the target is a URL. Face detection runs only when `face_recognition` is installed. GPS EXIF, when present, is converted to decimal coordinates and may be reverse-geocoded with Nominatim.

Findings include `source`, `exif`, `reverse_search`, `faces`, `geolocation`, and `hashes`.

This collector is on by default for image inputs.

Tests use synthetic image bytes and local files. They do not fetch live photos.
