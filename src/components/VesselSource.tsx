export function VesselSource({ url, note }: { url?: string | null; note?: string | null }) {
  if (!url && !note) return null;
  return <details style={{ fontSize: '.78rem', lineHeight: 1.5, marginTop: 8 }}>
    <summary>Nguồn và phạm vi thông số tàu</summary>
    {url && <a href={url} target="_blank" rel="noreferrer">Mở công bố gốc về kích thước và mớn nước</a>}
    {note && <p>{note}</p>}
  </details>;
}
