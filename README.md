# RSS Foundry

RSS Foundry discovers article links on a public website page and generates an
RSS 2.0 feed with publisher details. Preview the XML in the browser, copy it, or
download it as `feed.xml`.

## Run locally

```bash
pip install -r requirements.txt
uvicorn src.app:app --reload
```

Open [http://localhost:8000](http://localhost:8000). For API details, input
requirements, and security limits, see [src/README.md](src/README.md).

## Tests

```bash
pytest
```
