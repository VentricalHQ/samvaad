import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataTable, type Column } from "./table";

type Row = { id: string; name: string; calls: number };
const rows: Row[] = [
  { id: "a", name: "Pankaj", calls: 3 },
  { id: "b", name: "Asha", calls: 10 },
];
const columns: Column<Row>[] = [
  { header: "Name", render: (r) => r.name, sortValue: (r) => r.name },
  { header: "Calls", render: (r) => String(r.calls), sortValue: (r) => r.calls },
  { header: "Notes", render: () => "ok" },
];

// react-table 9 builds the table from the features DataTable registers: rendering it on the server proves the table is constructed, the headers and cells come out in row order,
// and only the columns that give a `sortValue` get a sort button. (Clicking a header needs a browser: it is not covered here.)
describe("DataTable", () => {
  const html = renderToStaticMarkup(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} />);

  it("renders the headers and one row per item, in order", () => {
    expect(html.indexOf("Name")).toBeLessThan(html.indexOf("Calls"));
    expect(html.indexOf("Pankaj")).toBeLessThan(html.indexOf("Asha"));
    expect(html.match(/<tr/g)?.length).toBe(1 + rows.length); // the header row and the two data rows
  });

  it("renders every column's cell for every row", () => {
    expect(html.match(/<td/g)?.length).toBe(rows.length * columns.length);
    expect(html).toContain(">3<");
    expect(html).toContain(">10<");
  });

  it("gives a sort button only to the columns that can sort", () => {
    expect(html.match(/<button/g)?.length).toBe(2); // Name and Calls, not Notes
  });

  it("shows the skeleton while loading", () => {
    expect(renderToStaticMarkup(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} loading />)).not.toContain("Pankaj");
  });

  it("renders a footer row aligned with the columns", () => {
    const withFooter = renderToStaticMarkup(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} footer={["Total", "13", ""]} />);
    expect(withFooter).toContain("<tfoot>");
    expect(withFooter).toContain("Total");
  });
});
