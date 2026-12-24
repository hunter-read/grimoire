import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RulesetsPanel from './RulesetsPanel'

const mockList = vi.fn()
const mockCreate = vi.fn()
const mockRemove = vi.fn()
const mockEntries = vi.fn()
const mockRemoveEntry = vi.fn()
const mockGetEntry = vi.fn()
const mockUpdateEntry = vi.fn()
const mockInstallable = vi.fn()
const mockBrowsePacks = vi.fn()
const mockImport = vi.fn()
const mockSchemas = vi.fn()
const mockTypes = vi.fn()
const mockCampaigns = vi.fn()
vi.mock('../../api', () => ({
  rulesets: {
    list: (...a: unknown[]) => mockList(...a),
    create: (...a: unknown[]) => mockCreate(...a),
    remove: (...a: unknown[]) => mockRemove(...a),
    entries: (...a: unknown[]) => mockEntries(...a),
    removeEntry: (...a: unknown[]) => mockRemoveEntry(...a),
    getEntry: (...a: unknown[]) => mockGetEntry(...a),
    updateEntry: (...a: unknown[]) => mockUpdateEntry(...a),
    installable: (...a: unknown[]) => mockInstallable(...a),
    browsePacks: (...a: unknown[]) => mockBrowsePacks(...a),
    installPack: vi.fn(),
    import: (...a: unknown[]) => mockImport(...a),
  },
  characters: { listSchemas: (...a: unknown[]) => mockSchemas(...a) },
  content: { types: (...a: unknown[]) => mockTypes(...a) },
  campaigns: { list: (...a: unknown[]) => mockCampaigns(...a) },
}))

const MINE = {
  id: 'r1',
  schema_id: 'dnd-5e-2024',
  name: 'Strahd house rules',
  campaign_id: 'c1',
  campaign_name: 'Curse of Strahd',
  editable: true,
  entry_count: 2,
  attribution: '',
}

const SERVER = {
  id: 'r2',
  schema_id: 'dnd-5e-2024',
  name: 'D&D 5e SRD',
  campaign_id: null,
  campaign_name: '',
  editable: false,
  entry_count: 109,
  attribution: 'Includes material from the SRD 5.2, CC BY 4.0.',
}

// The installed packs have their own tests; here they are stubbed, so these are
// about the rulesets half of the tab. The stub shows which sheets it was given.
vi.mock('./InstalledPacks', () => ({
  default: ({ schemas, onChanged }: { schemas: { name: string }[]; onChanged: () => void }) => (
    <section aria-label="installed packs">
      <button onClick={onChanged}>pack installed</button>
      packs for {schemas.map((s) => s.name).join(', ')}
    </section>
  ),
}))

const renderView = () => render(<RulesetsPanel />)

beforeEach(() => {
  vi.clearAllMocks()
  mockList.mockResolvedValue({ rulesets: [MINE, SERVER] })
  mockSchemas.mockResolvedValue({ schemas: [{ schema_id: 'dnd-5e-2024', name: 'D&D 5e' }] })
  mockCampaigns.mockResolvedValue([{ id: 'c1', name: 'Curse of Strahd' }])
  mockEntries.mockResolvedValue({
    entries: [
      { id: 'e1', content_type: 'spell', entry_id: 'hellfire', name: 'Hellfire', editable: true },
    ],
  })
  mockTypes.mockResolvedValue({ content_types: [{ name: 'spell', label_plural: 'Spells' }] })
  mockInstallable.mockResolvedValue({ packs: [] })
  mockBrowsePacks.mockResolvedValue({ packs: [], sources: [], errors: [], can_install: true })
})

describe('RulesetsPanel', () => {
  it('lists rulesets with the campaign each is for', async () => {
    renderView()
    expect(await screen.findByText('Strahd house rules')).toBeInTheDocument()
    // Which table a ruleset is for is the thing that matters most here.
    expect(screen.getByText(/Curse of Strahd/)).toBeInTheDocument()
    expect(screen.getByText(/Everyone on this server/)).toBeInTheDocument()
  })

  it('stays up while it reloads, so an open catalogue does too', async () => {
    renderView()
    const packs = await screen.findByLabelText('installed packs')
    mockList.mockResolvedValue({ rulesets: [{ ...MINE, name: 'Renamed rules' }] })
    await userEvent.click(screen.getByText('pack installed'))
    expect(await screen.findByText('Renamed rules')).toBeInTheDocument()
    // The very same section: one put up again would have lost what was open.
    expect(screen.getByLabelText('installed packs')).toBe(packs)
  })

  it('saves an exported ruleset as a file', async () => {
    renderView()
    const link = await screen.findByRole('link', { name: /Strahd house rules/ })
    expect(link).toHaveAttribute('href', '/api/rulesets/r1/export')
    expect(link).toHaveAttribute('download')
  })

  it('labels a personal ruleset as reaching only its owner', async () => {
    const imported = {
      ...SERVER,
      id: 'r3',
      name: 'Imported content',
      personal: true,
      editable: true,
      attribution: '',
    }
    mockList.mockResolvedValue({ rulesets: [imported] })
    renderView()
    await screen.findByText('Imported content')
    // A personal ruleset has no campaign either, but it is not the server's.
    expect(screen.getByText(/Only you/)).toBeInTheDocument()
    expect(screen.queryByText(/Everyone on this server/)).not.toBeInTheDocument()
  })

  it('creates a ruleset for a campaign', async () => {
    mockCreate.mockResolvedValue({ ...MINE, id: 'new' })
    renderView()
    await screen.findByText('Strahd house rules')

    await userEvent.click(screen.getByText('New ruleset'))
    await userEvent.type(screen.getByLabelText('Name'), 'Saturday extras')
    await userEvent.selectOptions(screen.getByLabelText('System'), 'dnd-5e-2024')
    await userEvent.selectOptions(screen.getByLabelText(/For campaign/i), 'c1')
    await userEvent.click(screen.getAllByText('New ruleset')[1])

    await waitFor(() =>
      expect(mockCreate).toHaveBeenCalledWith({
        schema_id: 'dnd-5e-2024',
        name: 'Saturday extras',
        campaign_id: 'c1',
      })
    )
  })

  it('creating without a campaign asks for a server ruleset', async () => {
    mockCreate.mockResolvedValue({ ...SERVER, id: 'new' })
    renderView()
    await screen.findByText('Strahd house rules')
    await userEvent.click(screen.getByText('New ruleset'))
    await userEvent.type(screen.getByLabelText('Name'), 'Core')
    await userEvent.selectOptions(screen.getByLabelText('System'), 'dnd-5e-2024')
    await userEvent.click(screen.getAllByText('New ruleset')[1])
    await waitFor(() =>
      expect(mockCreate).toHaveBeenCalledWith(expect.objectContaining({ campaign_id: null }))
    )
  })

  it('needs a sheet installed before a ruleset can be made', async () => {
    mockSchemas.mockResolvedValue({ schemas: [] })
    renderView()
    await waitFor(() => expect(screen.getByText('New ruleset').closest('button')).toBeDisabled())
  })

  it('opens a ruleset and lists its entries', async () => {
    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    expect(await screen.findByText('Hellfire')).toBeInTheDocument()
  })

  it('shows a read-only ruleset without editing controls', async () => {
    mockEntries.mockResolvedValue({
      entries: [
        {
          id: 'e2',
          content_type: 'spell',
          entry_id: 'fireball',
          name: 'Fireball',
          editable: false,
        },
      ],
    })
    renderView()
    await userEvent.click(await screen.findByText('D&D 5e SRD'))
    expect(await screen.findByText(/Read only/i)).toBeInTheDocument()
    expect(screen.queryByText('New entry')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Edit')).not.toBeInTheDocument()
  })

  it('renders a ruleset’s attribution verbatim', async () => {
    renderView()
    await userEvent.click(await screen.findByText('D&D 5e SRD'))
    expect(
      await screen.findByText(/Includes material from the SRD 5\.2, CC BY 4\.0\./)
    ).toBeInTheDocument()
  })

  it('offers an installed content pack for import', async () => {
    mockInstallable.mockResolvedValue({
      packs: [{ pack_id: 'dnd-5e-srd', name: 'D&D 5e SRD 5.2', entry_count: 109 }],
    })
    mockImport.mockResolvedValue({ imported: 109, skipped: 0, renamed: 0, overwritten: 0 })
    vi.spyOn(window, 'alert').mockImplementation(() => {})

    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    await userEvent.click(await screen.findByText(/Import D&D 5e SRD 5\.2/))
    await waitFor(() => expect(mockImport).toHaveBeenCalledWith('r1', { pack_id: 'dnd-5e-srd' }))
  })

  it('edits an entry with its saved values, not the empty list summary', async () => {
    mockTypes.mockResolvedValue({
      content_types: [
        {
          name: 'spell',
          label_plural: 'Spells',
          fields: {
            name: { type: 'text', label: 'Name' },
            description: { type: 'textarea', label: 'Description' },
          },
        },
      ],
    })
    mockGetEntry.mockResolvedValue({
      id: 'e1',
      content_type: 'spell',
      entry_id: 'hellfire',
      name: 'Hellfire',
      data: { name: 'Hellfire', description: 'Flames from below.' },
    })
    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    await userEvent.click(await screen.findByLabelText(/^Edit /))
    await waitFor(() => expect(mockGetEntry).toHaveBeenCalledWith('r1', 'e1'))
    expect(await screen.findByDisplayValue('Flames from below.')).toBeInTheDocument()
  })

  it('says so when the entries cannot be re-read after a save', async () => {
    mockGetEntry.mockResolvedValue({
      id: 'e1',
      content_type: 'spell',
      entry_id: 'hellfire',
      name: 'Hellfire',
      data: { name: 'Hellfire' },
    })
    mockUpdateEntry.mockResolvedValue({ id: 'e1', name: 'Hellfire' })
    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    await screen.findByText('Hellfire')
    mockEntries.mockRejectedValue(new Error('entries unavailable'))
    await userEvent.click(await screen.findByLabelText(/^Edit /))
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('entries unavailable')
    expect(mockUpdateEntry).toHaveBeenCalled()
  })

  it('deletes an entry after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    mockRemoveEntry.mockResolvedValue({})
    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    await userEvent.click(await screen.findByLabelText(/^Delete /))
    await waitFor(() => expect(mockRemoveEntry).toHaveBeenCalledWith('r1', 'e1'))
  })

  it('deletes a ruleset after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    mockRemove.mockResolvedValue({})
    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    await userEvent.click(await screen.findByText('Delete ruleset'))
    await waitFor(() => expect(mockRemove).toHaveBeenCalledWith('r1'))
  })

  it('backs out of an opened ruleset to the list', async () => {
    renderView()
    await userEvent.click(await screen.findByText('Strahd house rules'))
    await screen.findByText('Hellfire')
    await userEvent.click(screen.getByLabelText('Back'))
    // The list, not the page: the panel is embedded and draws no page chrome.
    expect(await screen.findByText('New ruleset')).toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    mockList.mockResolvedValue({ rulesets: [] })
    renderView()
    expect(await screen.findByText(/No rulesets yet/i)).toBeInTheDocument()
  })

  it('surfaces a load failure', async () => {
    mockList.mockRejectedValue(new Error('boom'))
    renderView()
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  })
})

describe('RulesetsPanel — importing a document', () => {
  it('pastes a ruleset into a chosen ruleset', async () => {
    mockImport.mockResolvedValue({
      imported: 2,
      skipped: 0,
      renamed: 0,
      overwritten: 0,
      failed: [],
    })
    vi.spyOn(window, 'alert').mockImplementation(() => {})
    renderView()
    await screen.findByText('Strahd house rules')

    await userEvent.click(screen.getByText('Import a document'))
    await userEvent.selectOptions(screen.getByLabelText('Import into'), 'r1')
    await userEvent.type(screen.getByLabelText(/Ruleset \(JSON or YAML\)/i), 'entries: {{}')
    await userEvent.click(screen.getByText('Import'))

    // Sent as text so the server reads JSON or YAML with one parser.
    await waitFor(() =>
      expect(mockImport).toHaveBeenCalledWith('r1', { text: 'entries: {}', conflict: 'skip' })
    )
  })

  it('only offers rulesets the user may edit', async () => {
    renderView()
    await screen.findByText('Strahd house rules')
    await userEvent.click(screen.getByText('Import a document'))

    const options = [...screen.getByLabelText('Import into').querySelectorAll('option')].map(
      (option) => option.value
    )
    // The server ruleset is read-only for this user, so importing into it would
    // only fail at the API.
    expect(options).toContain('r1')
    expect(options).not.toContain('r2')
  })

  it('passes the chosen conflict rule through', async () => {
    mockImport.mockResolvedValue({
      imported: 0,
      skipped: 0,
      renamed: 1,
      overwritten: 0,
      failed: [],
    })
    vi.spyOn(window, 'alert').mockImplementation(() => {})
    renderView()
    await screen.findByText('Strahd house rules')

    await userEvent.click(screen.getByText('Import a document'))
    await userEvent.selectOptions(screen.getByLabelText('Import into'), 'r1')
    await userEvent.selectOptions(screen.getByLabelText(/If it already exists/i), 'rename')
    await userEvent.type(screen.getByLabelText(/Ruleset \(JSON or YAML\)/i), 'entries: {{}')
    await userEvent.click(screen.getByText('Import'))

    await waitFor(() =>
      expect(mockImport).toHaveBeenCalledWith('r1', { text: 'entries: {}', conflict: 'rename' })
    )
  })

  it('reports a parse failure from the server', async () => {
    mockImport.mockRejectedValue(new Error('That ruleset is not valid JSON or YAML'))
    renderView()
    await screen.findByText('Strahd house rules')

    await userEvent.click(screen.getByText('Import a document'))
    await userEvent.selectOptions(screen.getByLabelText('Import into'), 'r1')
    await userEvent.type(screen.getByLabelText(/Ruleset \(JSON or YAML\)/i), 'nope')
    await userEvent.click(screen.getByText('Import'))

    expect(await screen.findByRole('alert')).toHaveTextContent(/not valid JSON or YAML/i)
  })

  it('cannot import with nothing to import into', async () => {
    mockList.mockResolvedValue({ rulesets: [SERVER] })
    renderView()
    await screen.findByText('D&D 5e SRD')
    // Nothing editable, so the action is disabled rather than failing later.
    expect(screen.getByText('Import a document').closest('button')).toBeDisabled()
  })
})

describe('RulesetsPanel — browsing content packs', () => {
  it('shows the installed content packs above the rulesets', async () => {
    renderView()
    await screen.findByText('Strahd house rules')
    // Packs are usable by every character as soon as they are installed, so
    // the tab leads with them - and they get the sheet names to label them by.
    expect(screen.getByRole('region', { name: 'installed packs' })).toHaveTextContent(
      'packs for D&D 5e'
    )
  })

  it('names a ruleset\u2019s sheet rather than its internal id', async () => {
    renderView()
    await screen.findByText('Strahd house rules')
    expect(screen.getAllByText(/D&D 5e ·/).length).toBeGreaterThan(0)
    expect(screen.queryByText(/dnd-5e-2024/)).not.toBeInTheDocument()
  })
})
