import { useTranslation } from 'react-i18next'
import PeopleNames from './PeopleNames'
import type { GameSession } from './sessionWhen'

export interface PlayedPeopleProps {
  players: GameSession['players']
  viewerId?: string
}

/** Who came to a session that was played, and who had a seat and didn't. */
export default function PlayedPeople({ players, viewerId }: PlayedPeopleProps) {
  const { t } = useTranslation()
  const came = players.filter((p) => p.attended)
  const missed = players.filter((p) => p.signed_up && !p.waiting && !p.attended)
  return (
    <>
      <PeopleNames
        label={t('gameSessions.came', { count: came.length })}
        people={came}
        viewerId={viewerId}
      />
      {missed.length > 0 && (
        <PeopleNames
          label={t('gameSessions.missed', { count: missed.length })}
          people={missed}
          viewerId={viewerId}
        />
      )}
    </>
  )
}
