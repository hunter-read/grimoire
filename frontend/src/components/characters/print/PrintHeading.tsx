import SheetPortrait from '../SheetPortrait'

interface Props {
  name: string
  sheetName: string
}

/**
 * Whose sheet this is, with their portrait - for a sheet without a layout of
 * its own, which has no place for either. A sheet that has one says so itself.
 */
export default function PrintHeading({ name, sheetName }: Props) {
  return (
    <header className="sheet-print-heading">
      <SheetPortrait />
      <div>
        <h1>{name}</h1>
        <p>{sheetName}</p>
      </div>
    </header>
  )
}
