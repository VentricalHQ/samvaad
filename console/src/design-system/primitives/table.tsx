import { useMemo, useState, type ReactNode } from "react";
import {
  createSortedRowModel,
  flexRender,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  sortFn_text,
  tableFeatures,
  useTable,
  type ColumnDef,
  type RowData,
  type SortingState,
} from "@tanstack/react-table";
import { ChevronDown, ChevronUp, ChevronsUpDown } from "lucide-react";
import { cn } from "../../lib/cn";
import { SkeletonRows } from "./states";

// react-table v9 only includes the features a table registers. DataTable sorts and nothing else (no filtering, paging or selection), so that is all it registers. The three sort
// functions are the ones the "auto" choice picks between for the strings and numbers a `sortValue` returns.
const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, text: sortFn_text, basic: sortFn_basic },
});

// Column keeps the project's render-prop shape so existing call-sites work unchanged. Provide
// `sortValue` to make a column sortable (UI-TRD §4.3 tables: sortable headers).
export type Column<T> = {
  header: string;
  render: (row: T) => ReactNode;
  sortValue?: (row: T) => string | number;
  className?: string;
};

// DataTable (UI-TRD §4.3): no zebra — hairline row dividers, sticky header, row hover, row
// click → drawer, sortable headers, density-aware row height (--row-h), skeleton while loading.
//
// `footer` renders a single <tfoot> row whose cells align 1:1 with `columns` — used for the
// report builder's totals. It lives inside the table rather than beside it so a total sits
// under the column it totals; sorting never reorders columns, so index alignment holds.
export function DataTable<T extends RowData>({
  columns,
  rows,
  onRowClick,
  rowKey,
  loading,
  footer,
}: {
  columns: Column<T>[];
  rows: T[];
  onRowClick?: (row: T) => void;
  rowKey: (row: T) => string;
  loading?: boolean;
  footer?: ReactNode[];
}) {
  const [sorting, setSorting] = useState<SortingState>([]);

  const colDefs = useMemo<ColumnDef<typeof features, T>[]>(
    () =>
      columns.map((c, i) => ({
        id: String(i),
        header: c.header,
        enableSorting: !!c.sortValue,
        accessorFn: c.sortValue ? (row: T) => c.sortValue!(row) : () => "",
        cell: (ctx) => c.render(ctx.row.original),
        meta: { className: c.className },
      })),
    [columns],
  );

  const table = useTable({
    features,
    data: rows,
    columns: colDefs,
    state: { sorting },
    onSortingChange: setSorting,
    getRowId: (row) => rowKey(row),
  });

  if (loading) return <SkeletonRows rows={6} cols={columns.length || 4} />;

  return (
    <div className="overflow-hidden rounded-card border border-border bg-surface">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-border">
              {table.getHeaderGroups()[0]?.headers.map((h) => {
                const sortable = h.column.getCanSort();
                const dir = h.column.getIsSorted();
                return (
                  <th
                    key={h.id}
                    className="sticky top-0 z-10 bg-surface px-5 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-subtle"
                  >
                    {sortable ? (
                      <button
                        type="button"
                        onClick={h.column.getToggleSortingHandler()}
                        className="inline-flex items-center gap-1 hover:text-text"
                      >
                        {flexRender(h.column.columnDef.header, h.getContext())}
                        {dir === "asc" ? (
                          <ChevronUp className="h-3 w-3" />
                        ) : dir === "desc" ? (
                          <ChevronDown className="h-3 w-3" />
                        ) : (
                          <ChevronsUpDown className="h-3 w-3 opacity-50" />
                        )}
                      </button>
                    ) : (
                      flexRender(h.column.columnDef.header, h.getContext())
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => (
              <tr
                key={row.id}
                onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                style={{ height: "var(--row-h)" }}
                className={cn(
                  "border-b border-border last:border-0",
                  onRowClick && "cursor-pointer transition-colors hover:bg-surface-2",
                )}
              >
                {row.getAllCells().map((cell) => (
                  <td
                    key={cell.id}
                    className={cn("px-5 py-2 align-middle text-text", (cell.column.columnDef.meta as { className?: string })?.className)}
                  >
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {footer && footer.length > 0 && (
            <tfoot>
              <tr className="border-t border-border bg-surface-2">
                {footer.map((cell, i) => (
                  <td key={i} className="px-5 py-2.5 align-middle text-sm font-medium text-text">
                    {cell}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  );
}
