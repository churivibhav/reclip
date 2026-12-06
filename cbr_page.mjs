// Print one entry of a RAR archive to stdout using the official unrar (WASM) that
// ships with get-comics. bsdtar can list old RARs but can't decode every method.
//   node cbr_page.mjs <archive> <entry name>
import { readFileSync } from "fs";
import { createRequire } from "module";

const require = createRequire("/opt/get-comics/package.json");
const { createExtractorFromData } = require("node-unrar-js");

const [archive, entry] = process.argv.slice(2);
const data = Uint8Array.from(readFileSync(archive)).buffer;
const extractor = await createExtractorFromData({ data });
const { files } = extractor.extract({ files: [entry] });
const file = [...files].find((f) => f.extraction);
if (file) {
  // Exit only once flushed: stdout to a pipe is async and exit() would truncate it.
  process.stdout.write(Buffer.from(file.extraction), () => process.exit(0));
} else {
  process.exit(1);
}
