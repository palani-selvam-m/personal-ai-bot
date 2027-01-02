// `columns`: [title, what to show, is it a number]. `bar`: the number that the first column's bar shows.
export default function Table({ rows, columns, bar, empty = "No activity in this period" }) {
  const most = bar ? Math.max(...rows.map(bar), 0) : 0;
  if (!rows.length) return <p className="muted">{empty}</p>;
  return (
    <div className="sideways">
      <table className="figures">
        <thead>
          <tr>{columns.map(([name, , number]) => <th key={name} className={number ? "number" : ""}>{name}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={row.user_id || row.name || i}>
              {columns.map(([name, show, number], n) => (
                <td key={name} className={number ? "number" : ""}>
                  {show(row)}
                  {n === 0 && most > 0 && (
                    <span className="share" aria-hidden="true"><i style={{ width: `${(100 * bar(row)) / most}%` }} /></span>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
