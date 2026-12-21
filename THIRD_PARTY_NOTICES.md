# Third-party notices

Arbor iCloud's installer includes the following software.

## icloudpd (icloud_photos_downloader), including pyicloud_ipd

Used to sign in to iCloud and to list and download from iCloud Photos.
https://github.com/icloud-photos-downloader/icloud_photos_downloader (release v1.36.2)

```
The MIT License (MIT)

Copyright (c) 2016 Nathan Broadbent

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Other components

- Python and its standard library (PSF License), bundled with PyInstaller (GPL with a bundling
  exception that allows this use).
- Python packages pulled in by icloudpd: requests, urllib3, certifi, keyring, srp, fido2, piexif,
  pytz, tzlocal, tzdata, schema, tqdm and their dependencies, each under its own permissive licence
  (MIT, BSD, Apache-2.0 or MPL-2.0 for certifi's data).
- Tauri and its Rust dependencies (MIT / Apache-2.0), React (MIT).
