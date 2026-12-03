import { citeOrder, parseInline, parseMarkdown } from './markdown-parse';

describe('parseMarkdown', () => {
  it('reads headings, paragraphs and lists', () => {
    const blocks = parseMarkdown('## Login\nSome text\nmore text\n\n- one\n- two\n\n1. a\n2. b');
    expect(blocks).toEqual([
      { type: 'heading', level: 2, inline: [{ type: 'text', text: 'Login' }] },
      { type: 'paragraph', inline: [{ type: 'text', text: 'Some text more text' }] },
      {
        type: 'list',
        ordered: false,
        items: [[{ type: 'text', text: 'one' }], [{ type: 'text', text: 'two' }]],
      },
      {
        type: 'list',
        ordered: true,
        items: [[{ type: 'text', text: 'a' }], [{ type: 'text', text: 'b' }]],
      },
    ]);
  });

  it('does not treat a # in the middle of a line as a heading', () => {
    expect(parseMarkdown('Meeting, ## Login [c1].')).toEqual([
      {
        type: 'paragraph',
        inline: [
          { type: 'text', text: 'Meeting, ## Login ' },
          { type: 'cite', label: 'c1' },
          { type: 'text', text: '.' },
        ],
      },
    ]);
  });

  it('keeps html as plain text', () => {
    const [block] = parseMarkdown('<img src=x onerror=alert(1)> <b>hi</b>');
    expect(block).toEqual({
      type: 'paragraph',
      inline: [{ type: 'text', text: '<img src=x onerror=alert(1)> <b>hi</b>' }],
    });
  });

  it('hides a half-typed marker at the end of a streaming answer', () => {
    expect(parseMarkdown('Refunds take days [c', true)).toEqual([
      { type: 'paragraph', inline: [{ type: 'text', text: 'Refunds take days' }] },
    ]);
    expect(parseMarkdown('Refunds [c1] now [c12', true)[0]).toMatchObject({
      inline: [
        { type: 'text', text: 'Refunds ' },
        { type: 'cite', label: 'c1' },
        { type: 'text', text: ' now' },
      ],
    });
    expect(parseMarkdown('Refunds [c', false)[0]).toMatchObject({
      inline: [{ type: 'text', text: 'Refunds [c' }],
    });
  });
});

describe('parseInline and citeOrder', () => {
  it('reads bold, code and markers', () => {
    expect(parseInline('a **b** `c` [c2]')).toEqual([
      { type: 'text', text: 'a ' },
      { type: 'bold', text: 'b' },
      { type: 'text', text: ' ' },
      { type: 'code', text: 'c' },
      { type: 'text', text: ' ' },
      { type: 'cite', label: 'c2' },
    ]);
  });

  it('numbers markers by first appearance', () => {
    expect(citeOrder('A [c2]. B [c1][c2]. C [c3]')).toEqual(['c2', 'c1', 'c3']);
    expect(citeOrder('nothing')).toEqual([]);
  });
});
