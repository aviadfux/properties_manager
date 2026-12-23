// What these screens read from agreement texts and Word files, exported for the API's tests
// (apps/api/tests/test_contracts.py): the Python reader must read the same values from the same texts.
// If this test fails after changing a reading rule, update the export and make the API agree:
//   npx vitest run src/data/contracts-export.test.ts --update
// All names and numbers are invented.
import { expect, it, vi } from "vitest";
import type { Language } from "@/domain/types";

// The screens' own test texts (agreements.test.ts), one per layout.
const filled = `הסכם ניהול
שנערך ונחתם ביום 15/01/2026

בין

\t\t\tעוגן ניהול נכסים בע"מ
\t\t\tמרחוב הדוגמה 1, תל אביב
\t\t\t(להלן: "חברת הניהול")\t\t\t\tמצד אחד

לבין

\t\t\tדנה כץ ת.ז. 207654328
\t\t\tמרח' הגפן 3, בת ים
\t\t\tטל: 050-765-4321
\t\t\t(להלן, ביחד ולחוד: "המזמין")\t\t\tמצד שני

הואיל\tוהמזמין הינו בעל מלוא הזכויות של דירת מגורים מס' 5 הנמצאת ברחוב הרצל 12 ברמת גן, הידוע כגוש 6123 חלקה 45 (להלן: "הנכס");
 תקופת ההסכם
 הצדדים מסכימים כי הסכם זה נקשר לתקופה של שנה אחת לפחות שתחילתה במועד חתימת הסכם זה.
דמי ניהול והוצאות
בתמורה לביצוע התחייבויותיה מתחייב המזמין לשלם לחברת הניהול דמי ניהול חודשיים בסך השווה ל- 400 ₪ + מע"מ כדין או 8.5% + מע"מ מסך דמי השכירות החודשיים, לפי הגבוה מבניהם (להלן: "דמי הניהול").
תשלום דמי הניהול יבוצע בתחילת כל רבעון החל ממועד חתימת הסכם זה.
_______________\t\t\t_____________
           המזמין\t\t\t\t  חברת הניהול`;

const TEXTS: Record<string, string> = {
  free_text: `הסכם ניהול נכסים
שנערך ונחתם בתל אביב בין עוגן ניהול נכסים, טלפון 03-555-0100, office@example.com (להלן: "החברה")
לבין משה לוי, ת.ז. 034827139, מרחוב הגפן 3, חיפה, טלפון 054-1234567, דוא"ל moshe@example.com (להלן: "הבעלים").
ההסכם בתוקף החל מיום 01/03/2026 ועד יום 28/02/2027.
הבעלים ישלם לחברה דמי ניהול בשיעור 6% משכר הדירה.`,
  word_table: "## The owner\nName:\nDana Katz Ltd\nPhone:\n050-765-4321",
  plain_sections:
    "Property Management Agreement\nThe management company\nName: Some Company\nThe owner\nName: Dana Katz\nPhone: 050-765-4321\nManaged properties\nHerzl 12 / 5, Ramat Gan",
  invisible_characters: "## הבעלים\nש​ם : ‏דנה כץ‏\nטלפון :  ‪050-765-4321‬\nדוא״ל：dana@example.com",
  abroad: "## The owner\nName: David Miller\nPhone: +44 20 7946 0958",
  co_owners: '## הבעלים\nשם: אבי פרץ\nת.ז.: 034827139\nשם: רחל פרץ\nת.ז.: 207654328\n## תנאים\nתקופת ההסכם: 01/12/2027 – 01/12/2026\nדמי ניהול: ₪500 לחודש + מע"מ',
  impossible_date: "Term: 31/02/2026 – 31/12/2026\nName: Dana Katz\nPhone: 050-765-4321",
  missing: "## הבעלים\nשם: פלוני\nת.ז.: 123456789",
  israeli_layout: filled,
  blank_template: filled
    .replace("15/01/2026", "__________")
    .replace("דנה כץ ת.ז. 207654328", "------ ת.ז. _________")
    .replace("הגפן 3, בת ים", "_________, בת ים")
    .replace("050-765-4321", "____________"),
  // As a PDF of a Word agreement reads: the owner's street left blank, the recital over two lines.
  pdf_layout: `הסכם ניהול
שנערך ונחתם ביום 01/10/2026
בין
קבוצת עוגן מ.ע. 00000000
מרחוב הדוגמה 1 תל אביב
(להלן: "חברת הניהול(" מצד אחד
לבין
דנה כץ ת.ז. 207654328
מרח' ______________
טל: 050-765-4321
(להלן, ביחד ולחוד: "המזמין(" מצד שני
הואיל והמזמין הינו בעל מלוא הזכויות הבלעדי של דירת מגורים מס' 34 בת 2 חדרים, קומה חמישית,
המצויה ברחוב הדקל 5, חולון, הידועה כגוש 7001 חלקה 23 (להלן: "הנכס")
והואיל והמזמין מעונין שחברת הניהול תנהל את הנכס עבורו
לפיכך הוסכם, הוצהר והותנה בין הצדדים כדלקמן:
8.1 בתמורה מתחייב המזמין לשלם לחברת הניהול דמי ניהול חודשיים בסך השווה ל- 8.5% בצירוף מע"מ כדין או סך של 400 ₪ לחודש, לפי הגבוה
8.2 תשלום דמי הניהול יבוצע בתחילת כל רבעון`,
  // "בין :" with the owner on the same line, "(שתיקרא להלן: …)".
  inline_parties: `בין : דנה כץ ת.ז. 207654328
מרח' הגפן 3, בת ים
(שתיקרא להלן: "המזמין(")
לבין : עוגן ניהול נכסים
(שתיקרא להלן: "החברה(")`,
  owner_first: 'בין\nדנה כץ, ת.ז. 207654328\n(להלן: "הבעלים") מצד אחד\nלבין\nעוגן ניהול נכסים\nטל: 03-555-0100\n(להלן: "החברה") מצד שני',
  english_free_text:
    "This agreement was made and signed on 3 March 2026 between Anchor Property Management and David Miller, ID 324567817, residing at 12 Rothschild Blvd, Tel Aviv, phone +972-50-345-6789.\nThe owner shall pay a management fee of 7% of the rent plus VAT, billed each quarter.\nThe property: an apartment at Weizmann 31 / 14, Kfar Saba, known as block 6550 parcel 12.",
};

const toBase64 = (bytes: Uint8Array) => btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(""));

it("exports what the screens read from agreements, for the API's tests", async () => {
  vi.resetModules();
  const { detailsIn, extractAgreement, splitAddress } = await import("./agreements");
  const { getFormValues, listAgreements } = await import("./api");
  const { readDocxText, writeDocx } = await import("./docx");
  const { decodeText } = await import("./documents");
  const { render, toBlocks } = await import("./templates");
  const sample = await import("./sample");
  const own = { name: sample.organization.name, phone: sample.organization.phone, email: sample.organization.email };

  // Every sample agreement, written with the agreement template in both languages, as text and as Word.
  const template = sample.formTemplates.find((t) => t.importable)!;
  const rendered: Record<string, string> = {};
  const words: Record<string, { base64: string; text: string }> = {};
  for (const a of await listAgreements()) {
    for (const language of ["he", "en"] as Language[]) {
      const text = render(template.body[language]!, "agreement", await getFormValues("agreement", a.id, language)).text;
      rendered[`${a.id}_${language}`] = text;
      const docx = writeDocx(toBlocks(text), { rtl: language === "he" });
      words[`${a.id}_${language}`] = { base64: toBase64(docx), text: await readDocxText(docx) };
    }
  }
  const texts = { ...TEXTS, ...rendered };
  const exported = {
    own,
    extracts: Object.fromEntries(Object.entries(texts).map(([k, text]) => [k, { text, extract: extractAgreement(text, own) }])),
    words,
    // Each property line read above, split into the parts of a new property.
    splits: Object.fromEntries(
      Object.values(texts)
        .flatMap((text) => extractAgreement(text, own).properties.map((p) => p.value))
        .concat(["הרצל 12 ברמת גן (גוש 6123, חלקה 45)", "Herzl 10, apartment 3, Tel Aviv", "דירה 4 ברחוב התמר 9"])
        .map((line) => [line, splitAddress(line)]),
    ),
    // Floor and rooms as sentences state them.
    details: Object.fromEntries(
      [
        "דירת מגורים מס' 34 בת 2 חדרים, קומה חמישית",
        "דירה בת 3.5 חדרים בקומה 2",
        "דירת 4 חד' בקומת קרקע",
        "קומה: -1, חדרים: 5",
        "Floor: 3, Rooms: 4",
        "a 3 room apartment on floor 12",
        "קומה 12 מתוך 20 ו-120 מ\"ר",
        "הרצל 12, רמת גן",
      ].map((line) => [line, detailsIn(line)]),
    ),
    // Hebrew in Windows-1255 (older programs) and UTF-16, as uploaded text files.
    decoded: {
      windows1255: { base64: toBase64(new Uint8Array([0xf9, 0xec, 0xe5, 0xed, 0x20, 0x31])), text: decodeText(new Uint8Array([0xf9, 0xec, 0xe5, 0xed, 0x20, 0x31])) },
      utf16: { base64: toBase64(new Uint8Array([0xff, 0xfe, 0xe9, 0x05, 0xdc, 0x05])), text: decodeText(new Uint8Array([0xff, 0xfe, 0xe9, 0x05, 0xdc, 0x05])) },
    },
  };
  await expect(JSON.stringify(exported, null, 2) + "\n").toMatchFileSnapshot("../../../api/tests/screens/contracts.json");
});
