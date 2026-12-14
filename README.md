# joshmound.com

Josh Mound's personal website, styled after WorldWideWeb and NeXTSTEP.

## Layout

- `docs/` is the published site. GitHub Pages serves it from the `main` branch, `/docs` folder.
- `src/NextPrototype.dc.html` is the design-canvas prototype the site is built from.
- `tools/build.py` turns the prototype into `docs/index.html` and `docs/app.js`. It compiles the prototype's template into a [Preact](https://preactjs.com/) render function and keeps the prototype's script as is.
- `tools/static/` holds the favicon, the home-screen icon and the link-preview image, which are copied into `docs/` on each build.

## Rebuilding

After changing the prototype, run:

```
python3 tools/build.py
```

The uploaded files the site uses (the audio, the PDF, the photo and the preview-image sheets) live in `docs/audio`, `docs/files` and `docs/images`. Builds keep them in place, and a new one only has to be added there once.
