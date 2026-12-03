import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { ToastProvider } from '../../components/Toast';
import { setCsrfToken } from '../../lib/api';
import { uploadDocument, type DocumentDetail, type DocumentItem } from './api';
import DocumentPage from './DocumentPage';
import DocumentsPage from './DocumentsPage';

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  uploadDocument: vi.fn(),
}));

function doc(over: Partial<DocumentItem> & { id: string; title: string }): DocumentItem {
  return {
    filename: `${over.title}.txt`,
    mime_type: 'text/plain',
    size_bytes: 2048,
    visibility: 'private',
    status: 'ready',
    error: null,
    owner_id: 'u1',
    owner_name: 'Alex Rivera',
    is_owner: true,
    locator_kind: 'section',
    created_at: '2026-11-19T12:00:00Z',
    updated_at: '2026-11-19T12:00:00Z',
    ...over,
  };
}

const mine = doc({ id: 'd1', title: 'Handbook' });
const shared = doc({
  id: 'd2',
  title: 'Policy',
  visibility: 'org',
  is_owner: false,
  owner_id: 'u2',
  owner_name: 'Sam Lee',
});
const failed = doc({
  id: 'd3',
  title: 'Scan',
  status: 'failed',
  error: 'No text found in this file.',
});
const counts = { processing: 0, ready: 2, failed: 1 };

type Handler = (init: RequestInit) => Response | Promise<Response>;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function mockApi(routes: Record<string, Handler>) {
  const calls: { key: string; init: RequestInit }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const key = `${init.method ?? 'GET'} ${String(input).replace(/^\/api\/v1/, '')}`;
      calls.push({ key, init });
      const route = routes[key];
      if (!route) return json({ error: { code: 'not_mocked', message: key } }, 404);
      return route(init);
    }),
  );
  return {
    calls,
    count: (key: string) => calls.filter((c) => c.key === key).length,
    body: (key: string) =>
      JSON.parse(String(calls.find((c) => c.key === key)?.init.body)) as unknown,
  };
}

function Where() {
  const loc = useLocation();
  return <output data-testid="where">{loc.pathname + loc.search}</output>;
}

const uploadButton = () =>
  within(screen.getByRole('dialog')).getByRole('button', { name: 'Upload' });

function renderList(entry = '/documents') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <ToastProvider>
        <DocumentsPage />
        <Where />
      </ToastProvider>
    </MemoryRouter>,
  );
}

const listAll = () => json({ items: [mine, shared, failed], next_cursor: null, meta: { counts } });

beforeEach(() => setCsrfToken('csrf-123'));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(uploadDocument).mockReset();
});

describe('DocumentsPage', () => {
  it('lists documents with status, owner and sharing controls', async () => {
    mockApi({ 'GET /documents?limit=20': listAll });
    renderList();
    expect(await screen.findByRole('link', { name: /Handbook/ })).toHaveAttribute(
      'href',
      '/documents/d1',
    );
    expect(screen.getByText('Shared by Sam Lee')).toBeInTheDocument();
    expect(screen.getByText('No text found in this file.')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(
      screen.getByRole('switch', { name: 'Share Handbook with the organization' }),
    ).toHaveAttribute('aria-checked', 'false');
    // Only the owner can delete or share.
    expect(screen.getByRole('button', { name: 'Delete Handbook' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete Policy' })).not.toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: /Share Policy/ })).not.toBeInTheDocument();
  });

  it('shows the empty state when there are no documents at all', async () => {
    mockApi({
      'GET /documents?limit=20': () =>
        json({
          items: [],
          next_cursor: null,
          meta: { counts: { processing: 0, ready: 0, failed: 0 } },
        }),
    });
    renderList();
    expect(await screen.findByText('No documents yet')).toBeInTheDocument();
  });

  it('asks the server for the chosen scope', async () => {
    const api = mockApi({
      'GET /documents?limit=20': listAll,
      'GET /documents?scope=shared&limit=20': () =>
        json({ items: [shared], next_cursor: null, meta: { counts } }),
    });
    renderList();
    await screen.findByText('Handbook');
    fireEvent.click(screen.getByRole('tab', { name: 'Shared with me' }));
    await waitFor(() => expect(screen.queryByText('Handbook')).not.toBeInTheDocument());
    expect(screen.getByText('Policy')).toBeInTheDocument();
    expect(api.count('GET /documents?scope=shared&limit=20')).toBe(1);
  });

  it('loads the next page with the cursor', async () => {
    const api = mockApi({
      'GET /documents?limit=20': () => json({ items: [mine], next_cursor: 'c2', meta: { counts } }),
      'GET /documents?limit=20&cursor=c2': () =>
        json({ items: [shared], next_cursor: null, meta: { counts } }),
    });
    renderList();
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('Policy')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
    expect(api.count('GET /documents?limit=20&cursor=c2')).toBe(1);
  });

  it('toggles sharing with a PATCH and rolls back when it fails', async () => {
    let fail = false;
    const api = mockApi({
      'GET /documents?limit=20': listAll,
      'PATCH /documents/d1': () =>
        fail
          ? json(
              { error: { code: 'not_document_owner', message: 'Only the owner can do this.' } },
              403,
            )
          : json({ ...mine, visibility: 'org' }),
    });
    renderList();
    const toggle = await screen.findByRole('switch', {
      name: 'Share Handbook with the organization',
    });
    fireEvent.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'true'));
    expect(api.body('PATCH /documents/d1')).toEqual({ visibility: 'org' });

    fail = true;
    fireEvent.click(toggle);
    expect(await screen.findByText('Only the owner can do this.')).toBeInTheDocument();
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'true'));
  });

  it('asks for confirmation before deleting', async () => {
    const api = mockApi({
      'GET /documents?limit=20': listAll,
      'DELETE /documents/d1': () => new Response(null, { status: 204 }),
    });
    renderList();
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Handbook' }));
    const dialog = screen.getByRole('dialog', { name: 'Delete this document?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(api.count('DELETE /documents/d1')).toBe(0);

    fireEvent.click(screen.getByRole('button', { name: 'Delete Handbook' }));
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Delete this document?' })).getByRole('button', {
        name: 'Delete',
      }),
    );
    await waitFor(() => expect(screen.queryByText('Handbook')).not.toBeInTheDocument());
    expect(api.count('DELETE /documents/d1')).toBe(1);
    expect(screen.getByText('Document deleted')).toBeInTheDocument();
  });

  it('validates the file in the upload dialog, then uploads', async () => {
    mockApi({ 'GET /documents?limit=20': listAll });
    vi.mocked(uploadDocument).mockResolvedValue(
      doc({ id: 'd9', title: 'notes', status: 'processing' }),
    );
    renderList('/documents?upload=1');
    const input = await screen.findByLabelText('Document file');
    fireEvent.change(input, { target: { files: [new File(['x'], 'tool.exe')] } });
    expect(screen.getByRole('alert')).toHaveTextContent('Unsupported file type');
    expect(uploadButton()).toBeDisabled();

    fireEvent.change(input, { target: { files: [new File([''], 'empty.txt')] } });
    expect(screen.getByRole('alert')).toHaveTextContent('The file is empty.');

    const big = new File(['x'], 'big.pdf');
    Object.defineProperty(big, 'size', { value: 21 * 1024 * 1024 });
    fireEvent.change(input, { target: { files: [big] } });
    expect(screen.getByRole('alert')).toHaveTextContent('limit is 20 MB');

    const file = new File(['hello'], 'notes.md');
    fireEvent.change(input, { target: { files: [file] } });
    expect(screen.getByLabelText('Title')).toHaveValue('notes');
    fireEvent.change(screen.getByLabelText('Who can see it'), { target: { value: 'org' } });
    fireEvent.click(uploadButton());
    await waitFor(() =>
      expect(uploadDocument).toHaveBeenCalledWith(
        { file, title: 'notes', visibility: 'org' },
        expect.any(Function),
      ),
    );
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/documents'));
    expect(screen.getByTestId('where')).not.toHaveTextContent('upload=1');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows an upload error from the server', async () => {
    mockApi({ 'GET /documents?limit=20': listAll });
    vi.mocked(uploadDocument).mockRejectedValue(new Error('This is not a valid PDF file.'));
    renderList('/documents?upload=1');
    fireEvent.change(await screen.findByLabelText('Document file'), {
      target: { files: [new File(['x'], 'a.pdf')] },
    });
    fireEvent.click(uploadButton());
    expect(await screen.findByText('This is not a valid PDF file.')).toBeInTheDocument();
    expect(uploadButton()).toBeEnabled();
  });
});

function detail(over: Partial<DocumentDetail> = {}): DocumentDetail {
  return { ...mine, chunk_count: 3, preview: 'Refunds take five days.', ...over };
}

function sectionPage(numbers: number[], next: string | null = null) {
  return {
    items: numbers.map((n) => ({ number: n, text: `Text of part ${n}.` })),
    next_cursor: next,
  };
}

function renderDetail(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <ToastProvider>
        <Routes>
          <Route path="/documents" element={<Where />} />
          <Route path="/documents/:id" element={<DocumentPage />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe('DocumentPage', () => {
  it('shows details, the cited page and the extracted pages', async () => {
    mockApi({
      'GET /documents/d1': () => json(detail({ locator_kind: 'page' })),
      'GET /documents/d1/sections?limit=50': () => json(sectionPage([1, 2, 3])),
    });
    renderDetail('/documents/d1?page=2');
    expect(await screen.findByRole('heading', { name: 'Handbook' })).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('page 2');
    expect(await screen.findByText('Text of part 1.')).toBeInTheDocument();
    expect(screen.getByText('3 passages')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Download' })).toHaveAttribute(
      'href',
      '/api/v1/documents/d1/download',
    );
  });

  it('shows every extracted section readably and marks the cited one', async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    mockApi({
      'GET /documents/d1': () =>
        json(detail({ filename: 'checklist.md', locator_kind: 'section' })),
      'GET /documents/d1/sections?limit=50': () =>
        json({
          items: [
            { number: 1, text: '# Release checklist' },
            {
              number: 2,
              text: '## Login and accounts\n- Fix the **login** bug\n- Run `make test`',
            },
          ],
          next_cursor: null,
        }),
    });
    renderDetail('/documents/d1?page=2');
    const sections = within(await screen.findByRole('list', { name: 'Sections' }));
    expect(sections.getByRole('heading', { name: 'Release checklist' })).toBeInTheDocument();
    expect(sections.getByRole('heading', { name: 'Login and accounts' })).toBeInTheDocument();
    expect(sections.getByText('login').tagName).toBe('STRONG');
    expect(sections.getByText('make test').tagName).toBe('CODE');
    expect(screen.queryByText(/^## /)).not.toBeInTheDocument();
    const cited = document.getElementById('section-2') as HTMLElement;
    expect(cited).toHaveAttribute('aria-current', 'location');
    expect(within(cited).getByText('Cited by Ask')).toBeInTheDocument();
    expect(document.getElementById('section-1')).not.toHaveAttribute('aria-current');
    await waitFor(() => expect(scroll).toHaveBeenCalled());
    expect(scroll.mock.instances[0]).toBe(cited);
  });

  it('keeps loading sections until the cited one is on screen', async () => {
    Element.prototype.scrollIntoView = vi.fn();
    const api = mockApi({
      'GET /documents/d1': () => json(detail({ locator_kind: 'page' })),
      'GET /documents/d1/sections?limit=50': () => json(sectionPage([1, 2], '2')),
      'GET /documents/d1/sections?limit=50&cursor=2': () => json(sectionPage([3, 4])),
    });
    renderDetail('/documents/d1?page=4');
    expect(await screen.findByText('Page 4')).toBeInTheDocument();
    expect(document.getElementById('section-4')).toHaveAttribute('aria-current', 'location');
    expect(api.count('GET /documents/d1/sections?limit=50&cursor=2')).toBe(1);
  });

  it('pages through the sections with a button when nothing is cited', async () => {
    mockApi({
      'GET /documents/d1': () => json(detail()),
      'GET /documents/d1/sections?limit=50': () => json(sectionPage([1], '1')),
      'GET /documents/d1/sections?limit=50&cursor=1': () => json(sectionPage([2])),
    });
    renderDetail('/documents/d1');
    expect(await screen.findByText('Text of part 1.')).toBeInTheDocument();
    expect(screen.queryByText('Text of part 2.')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Load more sections' }));
    expect(await screen.findByText('Text of part 2.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more sections' })).not.toBeInTheDocument();
  });

  it('lets a non-owner read but not change it', async () => {
    mockApi({
      'GET /documents/d2': () => json(detail({ ...shared, visibility: 'org' })),
      'GET /documents/d2/sections?limit=50': () => json(sectionPage([1])),
    });
    renderDetail('/documents/d2');
    expect(await screen.findByText('Sam Lee')).toBeInTheDocument();
    expect(screen.getByText('Whole organization')).toBeInTheDocument();
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Title')).not.toBeInTheDocument();
  });

  it('renames, deletes with confirmation and goes back to the list', async () => {
    const api = mockApi({
      'GET /documents/d1': () => json(detail()),
      'PATCH /documents/d1': () => json({ ...mine, title: 'Team handbook' }),
      'DELETE /documents/d1': () => new Response(null, { status: 204 }),
      'GET /documents/d1/sections?limit=50': () => json(sectionPage([1])),
    });
    renderDetail('/documents/d1');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Team handbook' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(api.body('PATCH /documents/d1')).toEqual({ title: 'Team handbook' }),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/documents'));
    expect(api.count('DELETE /documents/d1')).toBe(1);
  });

  it('shows a not found message when the document is hidden', async () => {
    mockApi({
      'GET /documents/x': () =>
        json({ error: { code: 'document_not_found', message: 'Document not found.' } }, 404),
    });
    renderDetail('/documents/x');
    expect(await screen.findByText('Document not found')).toBeInTheDocument();
  });

  it('shows the failure reason', async () => {
    mockApi({ 'GET /documents/d3': () => json(detail({ ...failed, preview: null })) });
    renderDetail('/documents/d3');
    expect(await screen.findByRole('alert')).toHaveTextContent('No text found in this file.');
    expect(screen.getByText('No text is indexed for this document.')).toBeInTheDocument();
  });
});
