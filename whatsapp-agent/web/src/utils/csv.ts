// Robust CSV → leads parser. Real-world exports (esp. Facebook Lead Ads) have
// many columns, quoted fields containing commas, and a header row — not a tidy
// "name,phone". This parser:
//   - auto-detects the delimiter (comma / tab / semicolon / pipe),
//   - respects double-quoted fields (RFC-4180 style, incl. "" escapes),
//   - detects a header and maps name/phone columns by known aliases,
//   - falls back to inferring the phone column by shape when there's no header,
//   - normalizes phone numbers and skips rows without a usable one.

export interface ParsedLead {
  name: string;
  phone: string;
}

export interface ParseResult {
  leads: ParsedLead[];
  skipped: number; // data rows dropped for lacking a usable phone
}

const NAME_KEYS = ["full_name", "name", "fullname", "contact_name", "lead_name", "customer_name"];
const FIRST_KEYS = ["first_name", "firstname", "given_name"];
const LAST_KEYS = ["last_name", "lastname", "surname", "family_name"];
const PHONE_KEYS = [
  "phone_number", "phone", "phone_no", "mobile", "mobile_number", "mobile_no",
  "whatsapp", "whatsapp_number", "contact_number", "number", "msisdn", "cell",
];

const norm = (s: string) => s.toLowerCase().trim().replace(/\s+/g, "_");

function detectDelimiter(line: string): string {
  const candidates = [",", "\t", ";", "|"];
  let best = ",";
  let bestCount = 0;
  for (const d of candidates) {
    const count = line.split(d).length - 1;
    if (count > bestCount) {
      best = d;
      bestCount = count;
    }
  }
  return best;
}

// Split one CSV record into fields, honoring double-quoted segments.
function splitLine(line: string, delim: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (inQuotes) {
      if (c === '"') {
        if (line[i + 1] === '"') {
          cur += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        cur += c;
      }
    } else if (c === '"') {
      inQuotes = true;
    } else if (c === delim) {
      out.push(cur);
      cur = "";
    } else {
      cur += c;
    }
  }
  out.push(cur);
  return out.map((s) => s.trim());
}

const digitsOf = (s: string) => s.replace(/\D/g, "");

function looksLikePhone(s: string): boolean {
  const d = digitsOf(s);
  return d.length >= 8 && d.length <= 15;
}

function normalizePhone(raw: string): string {
  const t = raw.trim();
  const plus = t.startsWith("+");
  const d = digitsOf(t);
  if (d.length < 8 || d.length > 15) return "";
  return plus ? `+${d}` : d;
}

export function parseLeadsCsv(text: string): ParseResult {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length === 0) return { leads: [], skipped: 0 };

  const delim = detectDelimiter(lines[0]);
  const headerCells = splitLine(lines[0], delim).map(norm);
  const findIdx = (keys: string[]) => headerCells.findIndex((c) => keys.includes(c));

  let nameIdx = findIdx(NAME_KEYS);
  let firstIdx = findIdx(FIRST_KEYS);
  let lastIdx = findIdx(LAST_KEYS);
  let phoneIdx = findIdx(PHONE_KEYS);
  const hasHeader = nameIdx !== -1 || phoneIdx !== -1 || firstIdx !== -1 || lastIdx !== -1;

  if (!hasHeader) {
    // No recognizable header: infer from the first row's shape.
    const cells = splitLine(lines[0], delim);
    phoneIdx = cells.findIndex(looksLikePhone);
    if (phoneIdx === -1) phoneIdx = cells.length > 1 ? 1 : 0;
    nameIdx = phoneIdx === 0 ? (cells.length > 1 ? 1 : -1) : 0;
  }

  const dataLines = hasHeader ? lines.slice(1) : lines;
  const leads: ParsedLead[] = [];
  let skipped = 0;

  for (const line of dataLines) {
    const cells = splitLine(line, delim);
    let phone = phoneIdx !== -1 ? normalizePhone(cells[phoneIdx] ?? "") : "";
    if (!phone) {
      const guess = cells.find(looksLikePhone); // scan any column as a last resort
      if (guess) phone = normalizePhone(guess);
    }
    if (!phone) {
      skipped++;
      continue;
    }

    let name = "";
    if (nameIdx !== -1 && cells[nameIdx]) {
      name = cells[nameIdx];
    } else if (firstIdx !== -1 || lastIdx !== -1) {
      name = [cells[firstIdx] ?? "", cells[lastIdx] ?? ""].join(" ").trim();
    }
    leads.push({ name: name.trim(), phone });
  }

  return { leads, skipped };
}
