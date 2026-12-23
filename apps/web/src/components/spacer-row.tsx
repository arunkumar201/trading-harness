/**
 * Stands in for the rows that are not drawn, so the scroll bar has the right length. One cell with
 * no colSpan: a wider one would give space to the columns that narrow panels hide.
 */
export function SpacerRow({ height }: { height: number }) {
  if (height <= 0) return null;
  return (
    <tr aria-hidden>
      <td aria-hidden style={{ height, padding: 0, border: 0 }} />
    </tr>
  );
}
