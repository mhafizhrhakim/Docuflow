import fs from "node:fs";
import { getDocument, OPS } from "pdfjs-dist/legacy/build/pdf.mjs";

let data;
if (process.argv[2] && !process.argv[2].startsWith("--")) {
  data = new Uint8Array(fs.readFileSync(process.argv[2]));
} else {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  data = new Uint8Array(Buffer.concat(chunks));
}

const pagesArgument = process.argv.find((argument) => argument.startsWith("--pages="));
const selectedPages = pagesArgument
  ? new Set(
      pagesArgument.slice("--pages=".length)
        .split(",")
        .map((value) => Number.parseInt(value, 10))
        .filter((value) => Number.isInteger(value) && value > 0),
    )
  : null;

const pdf = await getDocument({ data, verbosity: 0 }).promise;
try {
  process.stdout.write(`${JSON.stringify({ type: "start", total_pages: pdf.numPages })}\n`);

  for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
    const page = await pdf.getPage(pageNumber);
    const width = page.view[2];
    const height = page.view[3];

    // Text content is collected for every page as a low-cost fallback when
    // PyMuPDF's text layer is incomplete. Expensive operator lists are only
    // expanded for pages already routed to native/digital extraction.
    const content = await page.getTextContent();
    const inspectOperators = !selectedPages || selectedPages.has(pageNumber);
    const operators = inspectOperators ? await page.getOperatorList() : null;
    const textItems = content.items
      .filter((item) => item.str?.trim())
      .map((item) => {
        const bottom = height - item.transform[5];
        const itemHeight = Math.max(item.height, 1);
        return {
          text: item.str,
          x0: item.transform[4],
          y0: bottom - itemHeight,
          x1: item.transform[4] + item.width,
          y1: bottom,
        };
      });

    const rectangles = [];
    for (let index = 0; operators && index < operators.fnArray.length; index += 1) {
      if (operators.fnArray[index] !== OPS.constructPath) continue;
      const [pathOps, coordinates] = operators.argsArray[index] ?? [];
      if (pathOps?.length !== 1 || pathOps[0] !== OPS.rectangle || coordinates?.length !== 4) continue;
      const [x, y, rectWidth, rectHeight] = coordinates;
      const x1 = x + rectWidth;
      if (
        x > 5 && x1 < width - 5 && rectWidth > 4 && rectWidth < width * 0.95
        && rectHeight > 5 && rectHeight < 45 && y > 5 && y + rectHeight < height - 5
      ) {
        rectangles.push([x, y, x1, y + rectHeight]);
      }
    }

    const pageData = {
      page_number: pageNumber,
      width,
      height,
      text_items: textItems,
      rectangles,
      operators_skipped: !inspectOperators,
    };
    process.stdout.write(`${JSON.stringify({ type: "page", page_number: pageNumber, data: pageData })}\n`);
  }

  process.stdout.write(`${JSON.stringify({ type: "complete", total_pages: pdf.numPages })}\n`);
} finally {
  await pdf.destroy();
}
