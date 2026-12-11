import re

def extract_section(markdown_text: str, section_names: list) -> str:
    pattern = re.compile(
        rf"^#+\s*({'|'.join(section_names)})\s*$(.*?)(?=^#+\s|\Z)",
        re.IGNORECASE | re.MULTILINE | re.DOTALL
    )
    match = pattern.search(markdown_text)
    if match:
        return match.group(2).strip()
    return ""