export const MAX_DOCUMENT_BYTES = 20 * 1024 * 1024;
const EXTENSIONS = ['.txt', '.md', '.pdf', '.docx'];
export const ACCEPT = EXTENSIONS.join(',');

export const MSG_UNSUPPORTED = 'Unsupported file type. Use a TXT, MD, PDF or DOCX file.';
export const MSG_TOO_LARGE = 'File is too large. The limit is 20 MB.';
export const MSG_EMPTY = 'The file is empty.';

export function validateDocument(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!EXTENSIONS.some((ext) => name.endsWith(ext))) return MSG_UNSUPPORTED;
  if (file.size === 0) return MSG_EMPTY;
  if (file.size > MAX_DOCUMENT_BYTES) return MSG_TOO_LARGE;
  return null;
}
