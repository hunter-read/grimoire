import { useEffect } from 'react'
import { campaigns } from '../api'

/**
 * Tells the server the campaign was opened, which is what the campaigns list is
 * sorted by. Reading a campaign doesn't, so each page that is one says so.
 */
export function useRecordCampaignOpened(campaignId: string | undefined) {
  useEffect(() => {
    if (!campaignId) return
    // Only the list's order hangs on it: nothing to say if it fails.
    campaigns.open(campaignId).catch(() => {})
  }, [campaignId])
}
