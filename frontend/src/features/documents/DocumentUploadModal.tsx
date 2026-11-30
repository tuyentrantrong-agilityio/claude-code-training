import { useRef, useState, type DragEvent, type FormEvent } from 'react';
import { Modal } from '../../components/Modal';
import { fmtSize, stripExtension } from '../meetings/upload-validation';
import { uploadDocument, type DocumentItem, type Visibility } from './api';
import { ACCEPT, validateDocument } from './upload-validation';

const field =
  'h-[38px] rounded-control border border-line bg-surface px-3 text-ink disabled:opacity-60';

interface DocumentUploadModalProps {
  onClose: () => void;
  onUploaded: (doc: DocumentItem) => void;
}

export function DocumentUploadModal({ onClose, onUploaded }: DocumentUploadModalProps) {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [visibility, setVisibility] = useState<Visibility>('private');
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);

  const uploading = progress !== null;

  const choose = (picked: File | undefined) => {
    if (!picked) return;
    const problem = validateDocument(picked);
    setError(problem);
    if (problem) {
      setFile(null);
      return;
    }
    setFile(picked);
    setTitle(stripExtension(picked.name));
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (!uploading) choose(e.dataTransfer.files[0]);
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file || uploading) return;
    setError(null);
    setProgress(0);
    try {
      const doc = await uploadDocument(
        { file, visibility, title: title.trim() || undefined },
        (f) => setProgress(f),
      );
      onUploaded(doc);
    } catch (err) {
      setProgress(null);
      setError(err instanceof Error ? err.message : 'Something went wrong');
    }
  };

  const percent = Math.round((progress ?? 0) * 100);

  return (
    <Modal title="Upload a document" onClose={uploading ? () => undefined : onClose}>
      <form onSubmit={(e) => void onSubmit(e)} className="flex flex-col gap-3.5">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={`flex flex-col items-center gap-1 rounded-[14px] border-[1.5px] border-dashed px-4 py-7 text-center ${
            dragging ? 'border-accent bg-accent-soft' : 'border-line bg-sunken'
          }`}
        >
          <button
            type="button"
            disabled={uploading}
            onClick={() => input.current?.click()}
            className="cursor-pointer border-0 bg-transparent p-0 font-semibold text-ink disabled:cursor-default"
          >
            Drop a document here
          </button>
          <span className="text-[0.85rem] text-muted">
            or click to choose a TXT, MD, PDF or DOCX file (up to 20 MB)
          </span>
          {file && (
            <span className="mt-1.5 text-[0.9rem]">
              <b>{file.name}</b> <span className="text-muted">({fmtSize(file.size)})</span>
            </span>
          )}
          <input
            ref={input}
            type="file"
            accept={ACCEPT}
            aria-label="Document file"
            className="hidden"
            onChange={(e) => {
              choose(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
        </div>

        <label className="flex flex-col gap-1 text-[0.85rem] font-semibold">
          Title
          <input
            type="text"
            value={title}
            disabled={uploading}
            onChange={(e) => setTitle(e.target.value)}
            className={`${field} font-normal`}
          />
        </label>

        <label className="flex flex-col gap-1 text-[0.85rem] font-semibold">
          Who can see it
          <select
            value={visibility}
            disabled={uploading}
            onChange={(e) => setVisibility(e.target.value as Visibility)}
            className={`${field} font-normal`}
          >
            <option value="private">Only me</option>
            <option value="org">Whole organization</option>
          </select>
        </label>

        {uploading && (
          <div
            role="progressbar"
            aria-label="Upload progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            className="h-2 overflow-hidden rounded-full bg-sunken"
          >
            <div className="h-full bg-accent" style={{ width: `${percent}%` }} />
          </div>
        )}

        {error && (
          <p role="alert" className="text-[0.88rem] text-bad">
            {error}
          </p>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={!file || uploading}
            className="h-[38px] cursor-pointer rounded-control border-0 bg-accent px-4 font-semibold text-accent-ink disabled:cursor-default disabled:opacity-50"
          >
            {uploading ? 'Uploading' : 'Upload'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
