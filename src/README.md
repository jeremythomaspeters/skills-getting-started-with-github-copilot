# RSS Foundry

RSS Foundry turns a public website page into an RSS 2.0 feed. It discovers up
to 20 same-site article links, adds publisher information, and lets you preview,
copy, or download the generated XML.

## Run locally

From the repository root:

```bash
pip install -r requirements.txt
uvicorn src.app:app --reload
```

Open [http://localhost:8000](http://localhost:8000) in your browser. The source
page must be publicly reachable and return HTML. The generator does not execute
page JavaScript; it discovers links present in the returned HTML.

## API

`POST /api/generate` accepts:

```json
{
  "website_url": "https://example.com/news",
  "publisher_name": "Example News",
  "publisher_email": "editor@example.com"
}
```

The response contains the discovered articles and the RSS XML in `feed_xml`.
For example:

```bash
curl -X POST http://localhost:8000/api/generate \
  -H "Content-Type: application/json" \
  -d '{"website_url":"https://example.com/news","publisher_name":"Example News","publisher_email":"editor@example.com"}'
```

Only standard HTTP(S) ports and public IP addresses are accepted. Redirects are
revalidated, page downloads are limited to 2 MiB, and at most 20 article links
are included.

## Tests

```bash
pytest
```
