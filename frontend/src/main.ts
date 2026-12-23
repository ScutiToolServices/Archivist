import { createApp } from 'vue'
import '@fontsource-variable/inter'
import './styles/index.css'
import { apiKey } from './api/api'
import { archivistApi } from './api/archivist'
import App from './App.vue'
import { trackIntent } from './lib/intent'
import { createAppRouter, sessionEnded } from './router'
import { trackPlaceholders } from './ui/placeholders'
import { trackPressFocus } from './ui/press-focus'
import { trackTheme } from './ui/theme'

const api = archivistApi(() => sessionEnded(router))
const router = createAppRouter(api)

trackTheme()
trackPressFocus()
trackPlaceholders()
trackIntent(router, api)
createApp(App).provide(apiKey, api).use(router).mount('#app')
