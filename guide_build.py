"""Render the release's public Markdown into a self-contained Manager manual."""
from html import escape
from pathlib import PurePosixPath
import posixpath
import re
from urllib.parse import unquote, urlsplit

HEADING = re.compile(r'^(#{1,6})\s+(.+)$')
LIST = re.compile(r'^\s*([-*+]|\d+\.) +(.+)$')
TABLE_RULE = re.compile(r'^\|?[ :|\-]+\|$')
INLINE = re.compile(r'(!?)\[([^\]]+)\]\(([^ )]+)\)|`([^`]+)`|\*\*(.+?)\*\*|(?<!\w)\*([^*]+)\*')


def slug(title):
    return re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')


def inline(text, source, paths):
    parts = []
    end = 0
    for match in INLINE.finditer(text):
        parts.append(escape(text[end:match.start()]))
        image, label, href, code, bold, emphasis = match.groups()
        if href:
            url = urlsplit(href)
            if image:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(source),unquote(url.path)))
                if not url.scheme and not url.netloc and target == 'assets/bcm-icon.png':
                    parts.append(f'<img src="/icon.png" alt="{escape(label)}" width="64" height="64">')
                else:
                    parts.append(escape(label))
            elif url.scheme in ('https','http') and url.netloc:
                parts.append(f'<a href="{escape(href)}" target="_blank" rel="noopener noreferrer">{escape(label)}</a>')
            elif not url.scheme and not url.netloc:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(source),unquote(url.path))) if url.path else source
                anchor = '#' + url.fragment if url.fragment else ''
                guide = paths.get(target)
                if guide:
                    parts.append(f'<a href="#{escape(guide+anchor)}" data-guide="{escape(guide)}" '
                                 f'data-anchor="{escape(url.fragment)}">{escape(label)}</a>')
                else:
                    parts.append(escape(label))
            else:
                parts.append(escape(label))
        elif code:
            parts.append('<code>'+escape(code)+'</code>')
        elif bold:
            parts.append('<strong>'+escape(bold)+'</strong>')
        else:
            parts.append('<em>'+escape(emphasis)+'</em>')
        end = match.end()
    parts.append(escape(text[end:]))
    return ''.join(parts)


def render(text, source, paths):
    lines = text.splitlines()
    result, sections, paragraph = [], [], []
    used = set()
    index = 0

    def formatted(value):
        return inline(value,source,paths)

    def flush():
        if paragraph:
            result.append('<p>'+formatted(' '.join(paragraph))+'</p>')
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        index += 1
        if not line.strip():
            flush()
        elif line.startswith('```'):
            flush()
            block = []
            while index < len(lines) and not lines[index].startswith('```'):
                block.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            result.append('<pre><code>'+escape('\n'.join(block))+'</code></pre>')
        elif match := HEADING.match(line):
            flush()
            depth, title = match.groups()
            heading = slug(title)
            suffix = 1
            while heading in used:
                heading = f'{slug(title)}-{suffix}'
                suffix += 1
            used.add(heading)
            sections.append({'title':title,'anchor':heading,'depth':len(depth)})
            level = min(6,len(depth)+1)
            result.append(f'<h{level} id="guide-{escape(heading)}">{formatted(title)}</h{level}>')
        elif line.startswith('|') and index < len(lines) and TABLE_RULE.fullmatch(lines[index]):
            flush()
            cells = lambda value: [part.strip() for part in re.split(r'(?<!\\)\|',value.strip('|'))]
            result.append('<div class="guide-table" tabindex="0" role="region" aria-label="Guide table"><table><thead><tr>'+
                          ''.join('<th scope="col">'+formatted(part)+'</th>' for part in cells(line))+
                          '</tr></thead><tbody>')
            index += 1
            while index < len(lines) and lines[index].startswith('|'):
                result.append('<tr>'+''.join('<td>'+formatted(part)+'</td>' for part in cells(lines[index]))+'</tr>')
                index += 1
            result.append('</tbody></table></div>')
        elif match := LIST.match(line):
            flush()
            tag = 'ol' if match[1][0].isdigit() else 'ul'
            result.append('<'+tag+'>')
            while match:
                result.append('<li>'+formatted(match[2])+'</li>')
                if index >= len(lines) or not (upcoming := LIST.match(lines[index])):
                    break
                if upcoming[1][0].isdigit() != (tag == 'ol'):
                    break
                match = upcoming
                index += 1
            result.append('</'+tag+'>')
        else:
            paragraph.append(line.strip())
    flush()
    title = sections[0]['title'] if sections else PurePosixPath(source).stem
    return {'title':title,'html':'\n'.join(result),'headings':sections[1:],'search':text}


def build_guides(root, files, version):
    paths = {file:file.removesuffix('.md').replace('documentation/','docs-') for file in files}
    return {'version':version,'guides':{
        paths[file]:render((root/file).read_text(encoding='utf-8'),file,paths) for file in files}}
