"""Markdown, Rich HTML, regular Telegram HTML, and LaTeX formatting utilities."""

import html as _html
import re

from utils import clean_html

_RICH_HTML_TAGS = [
    "a", "b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
    "code", "pre", "blockquote", "tg-spoiler", "tg-emoji", "mark", "sub", "sup",
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "aside", "ul", "ol", "li",
    "table", "thead", "tbody", "tr", "th", "td", "details", "summary", "figure",
    "figcaption", "tg-math", "tg-math-block", "footer", "hr", "cite", "input",
]
_REGULAR_HTML_TAGS = [
    "a", "b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
    "code", "pre", "blockquote", "tg-spoiler", "tg-emoji",
]
_HTML_ATTRIBUTES = {
    "a": ["href", "name"],
    "blockquote": ["expandable"],
    "code": ["class"],
    "details": ["open"],
    "input": ["type", "checked"],
    "table": ["bordered", "striped"],
    "td": ["colspan", "rowspan", "align", "valign"],
    "th": ["colspan", "rowspan", "align", "valign"],
    "tg-emoji": ["emoji-id"],
}
_HTML_PROTOCOLS = ["http", "https", "mailto", "tel", "tg"]


def _sanitize_rich_html(text: str) -> str:
    return clean_html(
        text[:32768],
        tags=_RICH_HTML_TAGS,
        attributes=_HTML_ATTRIBUTES,
        protocols=_HTML_PROTOCOLS,
        strip=True,
    )


def _sanitize_regular_html(text: str) -> str:
    text = re.sub(
        r"<h[1-6](?:\s+[^>]*)?>(.*?)</h[1-6]>",
        r"<b>\1</b>\n",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<li(?:\s+[^>]*)?>", "• ", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:td|th)>", " · ", text, flags=re.IGNORECASE)
    text = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</li>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:p|details|summary|footer|aside|figcaption)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<hr\s*/?>", "\n", text, flags=re.IGNORECASE)
    return clean_html(
        text,
        tags=_REGULAR_HTML_TAGS,
        attributes=_HTML_ATTRIBUTES,
        protocols=_HTML_PROTOCOLS,
        strip=True,
    )


def format_telegram_html(text: str) -> str:
    """Convert Markdown/HTML text into sanitized regular Telegram HTML."""
    return _sanitize_regular_html(_md_to_html(text or ""))


def _escape_mdv2(text: str) -> str:
    """Escape MarkdownV2 reserved chars outside $$...$$ blocks."""
    reserved = r'_*[]()~`>#+-=|{}.!'
    parts = re.split(r'(\$\$.*?\$\$)', text, flags=re.DOTALL)
    result = []
    for part in parts:
        if part.startswith('$$') and part.endswith('$$'):
            result.append(part)
        else:
            escaped = ''.join('\\' + c if c in reserved else c for c in part)
            result.append(escaped)
    return ''.join(result)


def _clean_plain_reply(text: str) -> str:
    text = re.sub(
        r'</?(?:a|b|strong|i|em|u|ins|s|strike|del|code|pre|blockquote|tg-spoiler|tg-emoji)(?:\s+[^>]*)?>',
        '',
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)
    text = text.replace('```', '').replace('`', '')
    text = re.sub(r'\*\*([^*\n]+)\*\*', r'\1', text)
    text = re.sub(r'\*([^*\n]+)\*', r'\1', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _md_table_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip('|').split('|')]


def _md_tables_to_html(text: str) -> str:
    """Convert markdown pipe tables -> <table> HTML."""
    lines = text.split('\n')
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        sep = lines[i + 1] if i + 1 < len(lines) else ''
        if line.strip().startswith('|') and '-' in sep and re.match(r'^\s*\|?[\s:|-]+\|?\s*$', sep.strip()):
            header = _md_table_row(line)
            i += 2
            body = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                body.append(_md_table_row(lines[i]))
                i += 1
            parts = ['<table bordered="true"><thead><tr>']
            parts.extend(f'<th>{c}</th>' for c in header)
            parts.append('</tr></thead><tbody>')
            for row in body:
                parts.append('<tr>')
                parts.extend(f'<td>{c}</td>' for c in row)
                parts.append('</tr>')
            parts.append('</tbody></table>')
            out.append(''.join(parts))
        else:
            out.append(line)
            i += 1
    return '\n'.join(out)


def _md_to_html(text: str) -> str:
    """Convert Markdown to HTML for Telegram Rich/HTML rendering."""
    if not text:
        return ""

    placeholders: list[str] = []

    def _stash(html_fragment: str) -> str:
        token = f"\x00CODEBLOCK{len(placeholders)}\x00"
        placeholders.append(html_fragment)
        return token

    text = re.sub(
        r"<(pre|code)(?:\s+[^>]*)?>.*?</\1>",
        lambda m: _stash(m.group(0)),
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"```(?:\w+)?\n?(.*?)```",
        lambda m: _stash(f"<pre>{_html.escape(m.group(1), quote=False)}</pre>"),
        text,
        flags=re.DOTALL,
    )
    text = re.sub(
        r"`([^`\n]+)`",
        lambda m: _stash(f"<code>{_html.escape(m.group(1), quote=False)}</code>"),
        text,
    )

    text = _md_tables_to_html(text)
    text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', text)

    def _heading_repl(match: re.Match) -> str:
        inner = match.group(1).strip()
        inner = re.sub(r'\*\*\*(?!\s|\*)(.+?)(?<!\s|\*)\*\*\*', r'<i>\1</i>', inner)
        inner = re.sub(r'\*\*(?!\s)(.+?)(?<!\s)\*\*', r'\1', inner)
        return f"<b>{inner}</b>"

    text = re.sub(r'^[ \t]*#{1,6}[ \t]+(.+?)[ \t]*#*$', _heading_repl, text, flags=re.MULTILINE)
    text = re.sub(r'^[ \t]*#{2,6}([^\s#].*?)[ \t]*#*$', _heading_repl, text, flags=re.MULTILINE)

    text = re.sub(
        r'(?<!\*)\*\*\*(?!\s|\*)([^\n]+?)(?<!\s|\*)\*\*\*(?!\*)',
        r'<b><i>\1</i></b>',
        text,
    )
    text = re.sub(
        r'\*\*(?!\s)((?:(?!\n\n|\*\*).)+?)(?<!\s)\*\*',
        r'<b>\1</b>',
        text,
        flags=re.DOTALL,
    )
    text = re.sub(
        r'\*\*(?!\s|\*)([^\n*]+?)[ \t]+\*\*',
        lambda m: f"<b>{m.group(1).strip()}</b>",
        text,
    )
    text = re.sub(
        r'\*\*[ \t]+([^\n*]+?)(?<!\s|\*)\*\*',
        lambda m: f"<b>{m.group(1).strip()}</b>",
        text,
    )
    text = re.sub(
        r'(?<!\*)\*(?!\s|\*)([^*\n]+?)(?<!\s|\*)\*(?!\*)',
        r'<i>\1</i>',
        text,
    )
    text = re.sub(r'(?<!\w)__(?!\s)([^_\n]+?)(?<!\s)__(?!\w)', r'<u>\1</u>', text)
    text = re.sub(r'~~(?!\s)(.+?)(?<!\s)~~', r'<s>\1</s>', text)
    text = re.sub(r'\|\|(?!\s)(.+?)(?<!\s)\|\|', r'<tg-spoiler>\1</tg-spoiler>', text)

    text = re.sub(r'<b>\s*<b>(.*?)</b>\s*</b>', r'<b>\1</b>', text, flags=re.DOTALL)

    for idx, fragment in enumerate(placeholders):
        text = text.replace(f"\x00CODEBLOCK{idx}\x00", fragment)

    if re.search(
        r'\\frac|\\int\b|\\sum\b|\\hbar|\\hat\{|\\mathbf\{|\\partial|\\nabla|\\infty|\\sqrt|\\begin\{|'
        r'e\^\{|\\times|\\cdot|\\pm|\\leq|\\geq|\\neq|\\approx|\\equiv|\\propto|\\sim|\\rightarrow|'
        r'\\Rightarrow|\\leftarrow|\\Leftarrow|\\leftrightarrow|\\Leftrightarrow|\\forall|\\exists|'
        r'\\in|\\notin|\\subset|\\supset|\\cup|\\cap|\\emptyset|\\mathbb|\\mathcal',
        text,
    ) and '$$' not in text:
        lines = text.split('\n')
        wrapped = []
        for line in lines:
            if re.search(r'\\frac|\\int\b|\\sum\b|\\hbar|\\hat\{|\\mathbf\{|\\partial|\\nabla|\\infty|\\sqrt|\\begin\{', line) and '$$' not in line:
                wrapped.append(f'$$\n{line.strip()}\n$$')
            else:
                wrapped.append(line)
        text = '\n'.join(wrapped)
    return text
