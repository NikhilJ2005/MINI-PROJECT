import { unzipSync } from "fflate";

export const MAX_FILES = 50;
const MAX_BYTES = 10 * 1024 * 1024;
const RESUME = /\.(pdf|docx|txt|png|jpe?g)$/i;

/**
 * Turn picked files into resumes to upload, opening ZIP files on the way.
 * Returns the resumes plus the files left out, each with a reason.
 */
export async function readFiles(picked) {
  const resumes = [];
  const skipped = [];
  const add = (name, size, getFile) => {
    if (!RESUME.test(name)) skipped.push({ name, reason: "Not a PDF, Word (.docx), text or image file" });
    else if (size > MAX_BYTES) skipped.push({ name, reason: "Larger than 10 MB" });
    else if (resumes.length >= MAX_FILES) skipped.push({ name, reason: `Only ${MAX_FILES} resumes at a time` });
    else resumes.push(getFile());
  };

  for (const file of picked) {
    if (!/\.zip$/i.test(file.name)) {
      add(file.name, file.size, () => file);
      continue;
    }
    try {
      // The filter runs before anything is unpacked, so only real resumes are.
      const wanted = [];
      const contents = unzipSync(new Uint8Array(await file.arrayBuffer()), {
        filter: (entry) => {
          const name = entry.name.split("/").pop();
          if (!name || name.startsWith(".") || entry.name.startsWith("__MACOSX/")) return false;
          const before = resumes.length;
          add(name, entry.originalSize, () => null);
          if (resumes.length === before) return false;
          wanted.push([entry.name, name, before]);
          return true;
        },
      });
      for (const [path, name, index] of wanted) resumes[index] = new File([contents[path]], name);
    } catch {
      skipped.push({ name: file.name, reason: "This ZIP file could not be opened" });
      for (let i = resumes.length - 1; i >= 0; i--) if (!resumes[i]) resumes.splice(i, 1);
    }
  }
  return { resumes, skipped };
}
