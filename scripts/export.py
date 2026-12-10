"""Export only the configured Notion page trees. Python standard library only."""
import json
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def get(path, body=None):
    for attempt in range(6):
        time.sleep(0.35)
        req = Request('https://api.notion.com/v1/' + path, data=json.dumps(body).encode() if body is not None else None, headers={
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + os.environ['NOTION_TOKEN'],
            'Notion-Version': '2026-12-01',
        })
        try:
            with urlopen(req, timeout=90) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise RuntimeError(f'Notion request failed: HTTP {error.code}, {path}') from None
            time.sleep(max(float(error.headers.get('Retry-After', 0)), 2 ** attempt))


def database_pages(database_id):
    database = get('databases/' + database_id)
    sources = database.get('data_sources')
    if sources is None:
        raise RuntimeError(f'Missing data sources for database {database_id}')
    for source in sources:
        body = {'page_size': 100}
        while True:
            result = get(f"data_sources/{source['id']}/query", body)
            for page in result['results']:
                if page.get('object') == 'page' and not page.get('archived'):
                    yield page['id']
            if not result.get('has_more'):
                break
            body['start_cursor'] = result['next_cursor']


def children(block_id):
    cursor = ''
    while True:
        result = get(f'blocks/{block_id}/children?page_size=100' + cursor)
        for block in result['results']:
            kind = block['type']
            if kind == 'child_page':
                yield block['id']
            elif kind == 'child_database':
                yield from database_pages(block['id'])
            elif block.get('has_children'):
                yield from children(block['id'])
        if not result.get('has_more'):
            break
        cursor = '&start_cursor=' + result['next_cursor']


def main():
    if not os.environ.get('NOTION_TOKEN'):
        raise RuntimeError('Add the NOTION_TOKEN repository Actions secret first.')
    queue = list(json.loads(Path('pages.json').read_text())['pages'])
    pages = {}
    while queue:
        page_id = queue.pop().replace('-', '')
        if page_id in pages:
            continue
        page = get('pages/' + page_id)
        title = next((''.join(t.get('plain_text', '') for t in p['title'])
                      for p in page['properties'].values() if p['type'] == 'title'), page_id)
        result = get(f'pages/{page_id}/markdown')
        if result.get('truncated') or result.get('unknown_block_ids'):
            raise RuntimeError(f'Incomplete Markdown for {page_id}; refusing partial export.')
        pages[page_id] = (title, result['markdown'])
        queue.extend(children(page_id))
    # Write only after the entire export succeeds. Keep old files as history;
    # loss of API access must never cause automatic deletion.
    target = Path('docs')
    target.mkdir(exist_ok=True)
    index = ['# Учебные материалы', '']
    for page_id, (title, markdown) in sorted(pages.items()):
        (target / (page_id + '.md')).write_text(markdown.rstrip() + '\n')
        label = title.replace('[', '').replace(']', '').replace('\n', ' ')
        index.append(f'- [{label}]({page_id}.md)')
    (target / 'README.md').write_text('\n'.join(index) + '\n')
    print(f'Exported {len(pages)} pages.')


if __name__ == '__main__':
    main()
