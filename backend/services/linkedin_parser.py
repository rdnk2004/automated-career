import zipfile
import zlib
import csv
import io
from typing import Dict, List, Any
from datetime import datetime

# A section must contain identifiable entries, not just arbitrary CSV columns.
IDENTITY_COLUMNS = {
    "profile.csv": ("Headline", "Summary", "Location", "Geo Location", "Profile Link"),
    "positions.csv": ("Company Name", "Title"),
    "education.csv": ("School Name", "Degree Name"),
    "skills.csv": ("Name",),
    "certifications.csv": ("Name",),
    "projects.csv": ("Title", "Name"),
    "volunteer.csv": ("Role", "Title", "Organization", "Company Name"),
    "honors.csv": ("Title", "Name"),
    "languages.csv": ("Name",),
    "publications.csv": ("Name", "Title"),
}
FILE_ALIASES = {
    "volunteering.csv": "volunteer.csv",
    "volunteering experiences.csv": "volunteer.csv",
    "awards.csv": "honors.csv",
    "honors and awards.csv": "honors.csv",
}
MAX_EXTRACTED_BYTES = 25 * 1024 * 1024


def normalize_date(date_str: str) -> str:
    """Normalize recognized dates without inventing a day or month."""
    value = (date_str or "").strip()
    for fmt in ("%b %Y", "%B %Y", "%m/%Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            date = datetime.strptime(value, fmt)
        except ValueError:
            continue
        return date.strftime("%Y-%m-%d" if "%d" in fmt else "%Y-%m")
    return value


def parse_csv_content(csv_bytes: bytes) -> List[Dict[str, str]]:
    """Read complete rows only. Never silently truncate a replacement section."""
    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = csv_bytes.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text), strict=True)
    names = reader.fieldnames or []
    if len(set(names)) != len(names) or "\x00" in text:
        raise ValueError("Invalid CSV header or content")
    rows = []
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Incomplete CSV row")
        if any(value.strip() for value in row.values()):
            rows.append({key: value.strip() for key, value in row.items()})
    return rows


def parse_zip(zip_bytes: bytes) -> Dict[str, Any]:
    """
    Parse a LinkedIn export ZIP file and extract all key CSVs.
    """
    result = {
        "profile": {},
        "positions": [],
        "education": [],
        "skills": [],
        "certifications": [],
        "projects": [],
        "volunteer": [],
        "honors": [],
        "languages": [],
        "publications": []
    }
    
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            seen = set()
            extracted_bytes = 0
            for entry in z.infolist():
                name = entry.filename.rsplit("/", 1)[-1].lower()
                name = FILE_ALIASES.get(name, name)
                if name not in IDENTITY_COLUMNS:
                    continue
                extracted_bytes += entry.file_size
                if extracted_bytes > MAX_EXTRACTED_BYTES:
                    raise ValueError("LinkedIn CSV files exceed the extraction limit")
                if name in seen:
                    raise ValueError("Duplicate LinkedIn CSV file")
                seen.add(name)
                rows = parse_csv_content(z.read(entry))
                if any(not any(row.get(field) for field in IDENTITY_COLUMNS[name]) for row in rows):
                    raise ValueError("Unrecognized or incomplete LinkedIn CSV record")
                if name == "profile.csv":
                    if len(rows) > 1:
                        raise ValueError("Expected one LinkedIn profile")
                    if rows:
                        row = rows[0]
                        result["profile"] = {
                            "headline": row.get("Headline", ""),
                            "summary": row.get("Summary", ""),
                            "location": row.get("Location", "") or row.get("Geo Location", ""),
                            "linkedin_url": row.get("Profile Link", "")
                        }
                        
                elif name == "positions.csv":
                    for row in rows:
                        result["positions"].append({
                            "title": row.get("Title", ""),
                            "company": row.get("Company Name", ""),
                            "description": row.get("Description", ""),
                            "location": row.get("Location", ""),
                            "start_date": normalize_date(row.get("Started On", "")),
                            "end_date": normalize_date(row.get("Finished On", ""))
                        })
                        
                elif name == "education.csv":
                    for row in rows:
                        result["education"].append({
                            "school": row.get("School Name", ""),
                            "degree": row.get("Degree Name", ""),
                            "field": row.get("Notes", "") or row.get("Field of Study", ""),
                            "start_date": normalize_date(row.get("Start Date", "")),
                            "end_date": normalize_date(row.get("End Date", ""))
                        })
                        
                elif name == "skills.csv":
                    for row in rows:
                        if row.get("Name"):
                            result["skills"].append({"name": row.get("Name")})
                            
                elif name == "certifications.csv":
                    for row in rows:
                        result["certifications"].append({
                            "name": row.get("Name", ""),
                            "authority": row.get("Authority", ""),
                            "url": row.get("URL") or row.get("Url", ""),
                            "date": normalize_date(row.get("Started On", ""))
                        })

                elif name == "projects.csv":
                    for row in rows:
                        result["projects"].append({
                            "title": row.get("Title", "") or row.get("Name", ""),
                            "description": row.get("Description", ""),
                            "url": row.get("URL") or row.get("Url", ""),
                            "start_date": normalize_date(row.get("Started On", "")),
                            "end_date": normalize_date(row.get("Finished On", ""))
                        })

                elif name == "volunteer.csv":
                    for row in rows:
                        result["volunteer"].append({
                            "role": row.get("Role", "") or row.get("Title", ""),
                            "organization": row.get("Organization", "") or row.get("Company Name", ""),
                            "cause": row.get("Cause", ""),
                            "description": row.get("Description", ""),
                            "start_date": normalize_date(row.get("Started On", "")),
                            "end_date": normalize_date(row.get("Finished On", ""))
                        })

                elif name == "honors.csv":
                    for row in rows:
                        result["honors"].append({
                            "title": row.get("Title", "") or row.get("Name", ""),
                            "issuer": row.get("Issuer", "") or row.get("Authority", ""),
                            "description": row.get("Description", ""),
                            "date": normalize_date(row.get("Issued On", ""))
                        })
                        
                elif name == "languages.csv":
                    for row in rows:
                        if row.get("Name"):
                            result["languages"].append({
                                "name": row.get("Name", ""),
                                "proficiency": row.get("Proficiency", "")
                            })

                elif name == "publications.csv":
                    for row in rows:
                        result["publications"].append({
                            "name": row.get("Name", "") or row.get("Title", ""),
                            "publisher": row.get("Publisher", ""),
                            "description": row.get("Description", ""),
                            "date": normalize_date(row.get("Published On", ""))
                        })
                            
    except (zipfile.BadZipFile, zlib.error, csv.Error, RuntimeError, EOFError, OSError) as exc:
        raise ValueError("Unreadable LinkedIn archive or CSV") from exc

    return result

def to_profile_sections(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Convert the parsed dictionary into a list of section dicts ready for DB insert.
    Consolidates items by category (e.g. all certifications in one certifications section).
    """
    sections = []
    
    if parsed.get("profile"):
        prof = parsed["profile"]
        if any(prof.get(field) for field in ("headline", "location", "linkedin_url")):
            sections.append({
                "section_type": "headline",
                "title": "Headline",
                "content": {
                    key: prof[key] for key in ("headline", "location", "linkedin_url") if prof.get(key)
                }
            })
        if prof.get("summary"):
            sections.append({
                "section_type": "about",
                "title": "Summary",
                "content": {
                    "summary": prof["summary"],
                    "text": prof["summary"]
                }
            })
            
    if parsed.get("positions"):
        sections.append({
            "section_type": "experience",
            "title": "Work Experience",
            "content": {"positions": parsed["positions"]}
        })
        
    if parsed.get("education"):
        sections.append({
            "section_type": "education",
            "title": "Education",
            "content": {"education": parsed["education"]}
        })

    if parsed.get("certifications"):
        sections.append({
            "section_type": "certifications",
            "title": "Certifications & Licenses",
            "content": {"certifications": parsed["certifications"]}
        })

    if parsed.get("projects"):
        sections.append({
            "section_type": "projects",
            "title": "Projects",
            "content": {"projects": parsed["projects"]}
        })
        
    if parsed.get("skills"):
        sections.append({
            "section_type": "skills",
            "title": "Skills",
            "content": {"skills": parsed["skills"]}
        })

    if parsed.get("volunteer"):
        sections.append({
            "section_type": "volunteer",
            "title": "Volunteering Experience",
            "content": {"volunteer": parsed["volunteer"]}
        })

    if parsed.get("honors"):
        sections.append({
            "section_type": "awards",
            "title": "Honors & Awards",
            "content": {"awards": parsed["honors"]}
        })

    if parsed.get("languages"):
        sections.append({
            "section_type": "languages",
            "title": "Languages",
            "content": {"languages": parsed["languages"]}
        })
        
    if parsed.get("publications"):
        sections.append({
            "section_type": "publications",
            "title": "Publications",
            "content": {"publications": parsed["publications"]}
        })

    return sections
