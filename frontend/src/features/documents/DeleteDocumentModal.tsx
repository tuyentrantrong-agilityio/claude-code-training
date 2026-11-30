import { Modal } from '../../components/Modal';
import { dangerButton, subtleButton } from '../meetings/report-styles';

interface DeleteDocumentModalProps {
  title: string;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function DeleteDocumentModal({
  title,
  busy,
  onCancel,
  onConfirm,
}: DeleteDocumentModalProps) {
  return (
    <Modal title="Delete this document?" onClose={onCancel}>
      <p>
        <b>{title}</b> and its search index will be removed. Ask can no longer cite it. This cannot
        be undone.
      </p>
      <div className="flex justify-end gap-2.5">
        <button type="button" className={subtleButton} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className={dangerButton} disabled={busy} onClick={onConfirm}>
          Delete
        </button>
      </div>
    </Modal>
  );
}
