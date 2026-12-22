import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { MemoryRouter, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import SystemDetailRoute from './SystemDetailRoute'

// The stub counts its own mounts: a remount runs the effect again, a re-render does not.
const mounts = vi.fn()
vi.mock('../views/SystemDetailView', () => ({
  default: function SystemDetailViewStub() {
    const { systemId } = useParams()
    useEffect(() => {
      mounts()
    }, [])
    return <div data-testid="system">system {systemId}</div>
  },
}))

function Go({ to, label }: { to: string; label: string }) {
  const navigate = useNavigate()
  return <button onClick={() => navigate(to)}>{label}</button>
}

function LocationProbe() {
  return <div data-testid="location">{useLocation().pathname}</div>
}

const routes = (
  <Routes>
    {['/systems/:systemId', '/systems/:systemId/compendium'].map((path) => (
      <Route
        key={path}
        path={path}
        element={
          <>
            <Go to="/systems/2" label="other system" />
            <Go to="/systems/1/compendium" label="compendium" />
            <SystemDetailRoute />
            <LocationProbe />
          </>
        }
      />
    ))}
  </Routes>
)

describe('SystemDetailRoute', () => {
  it('remounts the view when the system changes', async () => {
    mounts.mockClear()
    render(<MemoryRouter initialEntries={['/systems/1']}>{routes}</MemoryRouter>)
    expect(screen.getByTestId('system')).toHaveTextContent('system 1')
    expect(mounts).toHaveBeenCalledTimes(1)

    await userEvent.click(screen.getByRole('button', { name: 'other system' }))

    expect(await screen.findByText('system 2')).toBeInTheDocument()
    await waitFor(() => expect(mounts).toHaveBeenCalledTimes(2))
  })

  it("keeps the view when moving within one system's routes", async () => {
    mounts.mockClear()
    render(<MemoryRouter initialEntries={['/systems/1']}>{routes}</MemoryRouter>)
    expect(mounts).toHaveBeenCalledTimes(1)

    await userEvent.click(screen.getByRole('button', { name: 'compendium' }))

    // The route changed, yet it is still system 1 in the same instance.
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/systems/1/compendium')
    )
    expect(screen.getByTestId('system')).toHaveTextContent('system 1')
    expect(mounts).toHaveBeenCalledTimes(1)
  })

  it('remounts the view when the same system moves to another section', async () => {
    // A wargame opened under /library is moved to /armory: it starts over
    // there, with the Armory's saved filters.
    mounts.mockClear()
    render(
      <MemoryRouter initialEntries={['/library/system/1']}>
        <Routes>
          {['/library/system/:systemId', '/armory/system/:systemId'].map((path) => (
            <Route
              key={path}
              path={path}
              element={
                <>
                  <Go to="/armory/system/1" label="to the armory" />
                  <SystemDetailRoute />
                </>
              }
            />
          ))}
        </Routes>
      </MemoryRouter>
    )
    expect(mounts).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByRole('button', { name: 'to the armory' }))
    await waitFor(() => expect(mounts).toHaveBeenCalledTimes(2))
  })
})
