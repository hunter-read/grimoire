import type { IconType } from 'react-icons'
import {
  LuCompass,
  LuCrown,
  LuGlobe,
  LuMapPin,
  LuMessagesSquare,
  LuUser,
  LuUsersRound,
} from 'react-icons/lu'

/**
 * What kind of game a campaign is: any of these, or none. The same closed set
 * as the server's `services/campaigns/labels.py`, in the order they are shown.
 */
export const CAMPAIGN_LABELS = [
  'online',
  'in_person',
  'play_by_post',
  'west_marches',
  'multi_gm',
  'gm_less',
  'solo',
] as const

export type CampaignLabel = (typeof CAMPAIGN_LABELS)[number]

export const LABEL_ICONS: Record<CampaignLabel, IconType> = {
  online: LuGlobe,
  in_person: LuMapPin,
  play_by_post: LuMessagesSquare,
  west_marches: LuCompass,
  multi_gm: LuCrown,
  gm_less: LuUsersRound,
  solo: LuUser,
}

/** The labels of `stored` this version has, in order: a newer server may send others. */
export function knownLabels(stored: readonly string[] | null | undefined): CampaignLabel[] {
  return CAMPAIGN_LABELS.filter((label) => stored?.includes(label))
}
