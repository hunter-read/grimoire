import { useTranslation } from 'react-i18next'
import CollapsibleSection from '../CollapsibleSection'
import SettingsSection from '../SettingsSection'
import AddonsSection from '../AddonsSection'
import ContentPacksSection from '../ContentPacksSection'
import ConnectorServersSection from '../../connectors/ConnectorServersSection'
import type { SettingsVisibility } from '../registry'

interface AddonsAreaProps {
  /** Decides whether the installed connectors' server settings show. */
  visibility?: Pick<SettingsVisibility, 'connectors'>
}

/**
 * Community add-ons, where this server's own copy of each connector's service
 * is, and the character content packs installed from add-ons.
 */
export default function AddonsArea({ visibility }: AddonsAreaProps) {
  const { t } = useTranslation()
  return (
    <>
      <SettingsSection id="community-addons">
        <AddonsSection />
      </SettingsSection>
      {visibility?.connectors && (
        <SettingsSection id="connector-servers">
          <ConnectorServersSection />
        </SettingsSection>
      )}
      <CollapsibleSection
        id="content-packs"
        title={t('contentPacks.title')}
        description={t('settings.entries.contentPacksDesc')}
        storageKey="grimoire:settings:addons:content-packs"
      >
        <ContentPacksSection />
      </CollapsibleSection>
    </>
  )
}
