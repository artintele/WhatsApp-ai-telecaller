// ─────────────────────────────────────────────────────────────
// Caller identity — who is on the line, and how to address them.
//
// Rule the whole module exists for: NEVER call someone "sir" or
// "ma'am" on a guess. Until the caller's name is known the agent
// addresses them neutrally and asks (once, casually). Once a name is
// captured we guess gender from it — common Indian given names first,
// then conservative suffix rules — and only a confident guess unlocks
// the gendered address. Unsure → keep using the name, stay neutral.
// ─────────────────────────────────────────────────────────────

const FEMALE_NAMES = new Set([
  "priya", "pooja", "puja", "neha", "anjali", "kavya", "ananya", "aishwarya",
  "shreya", "sneha", "divya", "deepika", "riya", "diya", "sita", "gita",
  "geeta", "radha", "lakshmi", "laxmi", "saraswati", "parvati", "durga",
  "kavita", "sunita", "anita", "rita", "meena", "meera", "mira", "asha",
  "usha", "rekha", "seema", "reema", "nisha", "isha", "esha", "tanvi",
  "tanya", "sanya", "khushi", "simran", "preeti", "priti", "swati", "jyoti",
  "bhavana", "bhavya", "chitra", "aarti", "arti", "shweta", "sweta", "smita",
  "namrata", "mamta", "sarita", "savita", "vandana", "archana", "rachana",
  "sapna", "shalini", "nalini", "madhuri", "gauri", "gayatri", "aditi",
  "kriti", "smriti", "nidhi", "riddhi", "siddhi", "vidya", "sandhya",
  "sonali", "rupali", "anjana", "ranjana", "poonam", "neelam", "farah",
  "sana", "zoya", "fatima", "ayesha", "aisha", "sara", "sarah", "maria",
  "mary", "anu", "indu", "bindu", "chandni", "roshni", "nandini", "damini",
  "yamini", "ragini", "shivani", "bhavani", "rani", "vaani", "vani",
  "saloni", "mohini", "malini", "pallavi", "megha", "mansi", "kirti",
  "juhi", "payal", "komal", "sonam", "shruti", "srishti", "ishita",
  "ankita", "monika", "ritika", "kritika", "radhika", "mallika", "menaka",
  "renuka", "devika", "kanika", "tanishka", "anushka", "lavanya", "ramya",
  "sowmya", "soumya", "navya", "amrita", "babita", "sushma", "pushpa",
  "shobha", "lata", "hema", "prema", "padma", "uma", "suman",
]);

const MALE_NAMES = new Set([
  "rahul", "rohan", "rohit", "mohit", "amit", "sumit", "ankit", "ajay",
  "vijay", "sanjay", "akshay", "abhishek", "aditya", "arjun", "karan",
  "varun", "tarun", "arun", "kiran", "raj", "raja", "ravi", "dev", "devansh",
  "naveen", "praveen", "sachin", "nitin", "jatin", "chetan", "ketan",
  "gautam", "vikram", "vikas", "akash", "aakash", "prakash", "deepak",
  "dipak", "ashok", "alok", "anil", "sunil", "kapil", "rajesh", "ramesh",
  "suresh", "mahesh", "ganesh", "dinesh", "naresh", "mukesh", "rakesh",
  "lokesh", "hitesh", "ritesh", "jitesh", "nilesh", "kamlesh", "manoj",
  "anuj", "pankaj", "neeraj", "dhiraj", "suraj", "raju", "sonu", "monu",
  "harsh", "utkarsh", "adarsh", "sparsh", "yash", "kush", "ansh", "vansh",
  "shubham", "shivam", "satyam", "gaurav", "saurabh", "sourav", "vaibhav",
  "madhav", "keshav", "raghav", "pranav", "arnav", "atharv", "dhruv",
  "chiranth", "chirag", "pradeep", "sandeep", "kuldeep", "mohammed",
  "mohammad", "ahmed", "ali", "imran", "salman", "aamir", "shahrukh",
  "arman", "rehan", "faisal", "farhan", "irfan", "rizwan", "adnan",
  "junaid", "zaid", "hamza", "bilal", "yusuf", "ibrahim", "abdul",
  "krishna", "shiva", "ram", "shyam", "hari", "om", "dhruva", "nikhil",
  "akhil", "sahil", "rohit", "punit", "puneet", "vineet", "ashish",
  "manish", "satish", "girish", "harish", "jagdish", "atul", "rahul",
  "vishal", "vimal", "kunal", "kamal", "tejas",
  "parth", "kartik", "karthik", "aryan", "ayaan", "vivaan", "reyansh",
  "advait", "arjit", "arijit", "ankur", "abhay", "ajit", "amar", "aman",
  "naman", "raman", "roshan", "kishan", "kishore", "prashant", "nishant",
  "siddharth", "sarthak", "shashank", "mayank", "vivek", "abhinav",
]);

// Conservative suffix rules, used only when the name isn't in the lists.
// Each must be strongly one-gendered in Indian names; ambiguous endings
// ("-a": Aditya/Kavya, "-i": Ravi/Jyoti, "-an": Aryan/Simran) are excluded.
const FEMALE_SUFFIXES = ["ika", "ita", "ini", "ari", "avi", "iya", "isha", "akshi", "anjali", "priya", "wati", "vati", "bala", "lata", "mati"];
const MALE_SUFFIXES = ["esh", "ish", "eet", "ave", "dev", "raj", "ant", "anth", "arth", "inder", "jit", "jeet", "veer", "vir", "pal", "nath", "das", "lal", "ram", "kant", "kanth", "chand", "endra", "andra"];

/**
 * Guess gender from a first name. Returns "female" | "male" | null —
 * null means "not confident", and the agent then avoids sir/ma'am.
 */
export function guessGender(name) {
  const n = (name || "").trim().toLowerCase().split(/\s+/)[0]?.replace(/[^a-z]/g, "");
  if (!n || n.length < 3) return null;
  if (FEMALE_NAMES.has(n)) return "female";
  if (MALE_NAMES.has(n)) return "male";
  if (FEMALE_SUFFIXES.some((s) => n.endsWith(s))) return "female";
  if (MALE_SUFFIXES.some((s) => n.endsWith(s))) return "male";
  return null;
}

// Words that can follow "I am…" / "this is…" without being a name.
const NOT_NAME = new Set([
  "calling", "speaking", "here", "from", "about", "good", "morning",
  "evening", "afternoon", "fine", "okay", "ok", "yes", "no", "not",
  "never", "nothing", "sorry", "hello", "hi", "hey", "haan", "nahi",
  "ji", "sir", "madam", "maam", "the", "a", "an", "just", "also", "very",
  "interested", "looking", "asking", "telling", "saying", "wondering",
  "actually", "basically", "tell", "want", "wanted", "need", "why",
  "what", "who", "your", "my", "name", "is", "am", "i", "im", "it's",
  "its", "this", "that", "me", "mera", "naam", "hai", "main", "bol",
  "raha", "rahi", "hoon", "hun", "baat", "kar", "busy", "free",
  "in", "on", "at", "to", "of", "for", "with", "by", "and", "or", "but",
  "new", "old", "one", "two", "so", "if", "as", "up", "down", "out",
]);

const NAME_WORD = /^[a-zA-Zऀ-ॿ]{2,20}$/;

function cleanCandidate(raw) {
  const words = (raw || "")
    .split(/\s+/)
    .map((w) => w.replace(/[.,!?:;।'"]+$/g, "").replace(/^[.,!?:;।'"]+/g, ""))
    .filter((w) => w && NAME_WORD.test(w) && !NOT_NAME.has(w.toLowerCase()));
  if (!words.length || words.length > 2) return null;
  return words
    .map((w) => (/[ऀ-ॿ]/.test(w) ? w : w[0].toUpperCase() + w.slice(1).toLowerCase()))
    .join(" ");
}

const NAME_PATTERNS = [
  /(?:my name is|my name's|myself|i am|i'm|this is|name is|naam is)\s+([a-zA-Z]+(?:\s+[a-zA-Z]+)?)/i,
  /\b([a-zA-Z]+)\s+(?:speaking|here|this side|bol raha|bol rahi|baat kar raha|baat kar rahi)\b/i,
  /(?:mera naam|मेरा नाम)\s+([^\s]+(?:\s+[^\s]+)??)\s*(?:hai|है|$)/i,
  /(?:main|मैं)\s+([^\s]+)\s*(?:bol|बोल|baat|बात)/i,
];

/**
 * Pull the caller's name out of a transcript, if they gave one.
 * When `agentAskedName` (the agent's previous line asked for it), a bare
 * short reply ("Chiranth", "haan ji Rahul") also counts.
 */
export function extractName(transcript, { agentAskedName = false } = {}) {
  const t = (transcript || "").trim();
  if (!t) return null;
  for (const re of NAME_PATTERNS) {
    const m = t.match(re);
    if (m) {
      const name = cleanCandidate(m[1]);
      if (name) return name;
    }
  }
  if (agentAskedName) {
    const words = t.split(/\s+/);
    if (words.length <= 4) {
      const name = cleanCandidate(t);
      if (name) return name;
    }
  }
  return null;
}

/** Did the agent's last line ask for the caller's name? */
export function askedForName(agentText) {
  return /(your|aapka|apka|आपका)\s+(good\s+)?(name|naam|नाम)|नाम\s*(जान|बता)|naam\s*(jaan|bata)|may i know (your|the) name|who am i (speaking|talking)/i.test(
    agentText || ""
  );
}

/**
 * The per-turn prompt block that teaches the LLM how to address this
 * caller RIGHT NOW. Appended to the system prompt on every reply.
 */
export function identityDirective(caller) {
  if (!caller?.name) {
    return `

## CALLER IDENTITY — IMPORTANT
You do NOT know this caller's name yet.
- NEVER address them as "sir", "ma'am", "madam", or "sir ji" — you cannot know
  their gender. Address them neutrally ("aap" / "you") for now.
- Early in the call — right after you've acknowledged their first real ask —
  casually ask their name ONCE ("By the way, may I know your name?" /
  "वैसे, आपका नाम जान सकती हूँ?"). Weave it in naturally, don't interrogate.
- If you already asked earlier in this conversation, or they ignored or
  declined, do NOT ask again — just stay neutral.
- The moment they give their name, confirm it back once, warmly ("Okay
  <name> ji…"), then keep using it naturally.`;
  }
  const g = caller.gender;
  if (g === "female" || g === "male") {
    const title = g === "female" ? "ma'am" : "sir";
    const pron = g === "female" ? "her" : "him";
    return `

## CALLER IDENTITY
The caller's name is ${caller.name}, most likely ${g}.
- Address ${pron} as "${title}" — naturally, where an Indian receptionist
  would, not in every single line.
- Use the name itself RARELY — at most once or twice in the whole call (e.g.
  while confirming a booking). Do NOT keep repeating "${caller.name} ji".
- Never ask for their name again.`;
  }
  return `

## CALLER IDENTITY
The caller's name is ${caller.name}, but their gender is NOT certain from the
name — do NOT use "sir"/"ma'am".
- Address them neutrally; use "${caller.name} ji" only occasionally, never in
  every line.
- Never ask for their name again.`;
}
