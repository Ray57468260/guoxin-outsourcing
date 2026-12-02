import { createApp } from 'vue'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { makeInstaller } from 'element-plus/es/make-installer.mjs'
import { ElAlert } from 'element-plus/es/components/alert/index.mjs'
import { ElButton } from 'element-plus/es/components/button/index.mjs'
import { ElCard } from 'element-plus/es/components/card/index.mjs'
import { ElCheckbox } from 'element-plus/es/components/checkbox/index.mjs'
import { ElCol } from 'element-plus/es/components/col/index.mjs'
import { ElCollapse } from 'element-plus/es/components/collapse/index.mjs'
import { ElDatePicker } from 'element-plus/es/components/date-picker/index.mjs'
import { ElDescriptions } from 'element-plus/es/components/descriptions/index.mjs'
import { ElDialog } from 'element-plus/es/components/dialog/index.mjs'
import { ElDivider } from 'element-plus/es/components/divider/index.mjs'
import { ElDropdown } from 'element-plus/es/components/dropdown/index.mjs'
import { ElEmpty } from 'element-plus/es/components/empty/index.mjs'
import { ElForm } from 'element-plus/es/components/form/index.mjs'
import { ElIcon } from 'element-plus/es/components/icon/index.mjs'
import { ElImage } from 'element-plus/es/components/image/index.mjs'
import { ElInput } from 'element-plus/es/components/input/index.mjs'
import { ElInputNumber } from 'element-plus/es/components/input-number/index.mjs'
import { ElLink } from 'element-plus/es/components/link/index.mjs'
import { ElLoading } from 'element-plus/es/components/loading/index.mjs'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'
import { ElMessageBox } from 'element-plus/es/components/message-box/index.mjs'
import { ElPagination } from 'element-plus/es/components/pagination/index.mjs'
import { ElPopover } from 'element-plus/es/components/popover/index.mjs'
import { ElProgress } from 'element-plus/es/components/progress/index.mjs'
import { ElRadio } from 'element-plus/es/components/radio/index.mjs'
import { ElRow } from 'element-plus/es/components/row/index.mjs'
import { ElScrollbar } from 'element-plus/es/components/scrollbar/index.mjs'
import { ElSelect } from 'element-plus/es/components/select/index.mjs'
import { ElSkeleton } from 'element-plus/es/components/skeleton/index.mjs'
import { ElSpace } from 'element-plus/es/components/space/index.mjs'
import { ElSwitch } from 'element-plus/es/components/switch/index.mjs'
import { ElTable } from 'element-plus/es/components/table/index.mjs'
import { ElTabs } from 'element-plus/es/components/tabs/index.mjs'
import { ElTag } from 'element-plus/es/components/tag/index.mjs'
import { ElTooltip } from 'element-plus/es/components/tooltip/index.mjs'
import { ElUpload } from 'element-plus/es/components/upload/index.mjs'
import {
  ArrowDown,
  ArrowRight,
  Box,
  Calendar,
  Camera,
  Check,
  CircleCheckFilled,
  Connection,
  DataAnalysis,
  Document,
  EditPen,
  Expand,
  Filter,
  Fold,
  Histogram,
  Key,
  Loading,
  Odometer,
  OfficeBuilding,
  Plus,
  Right,
  SetUp,
  Stamp,
  TrendCharts,
  UploadFilled,
  User,
  Wallet,
} from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'

import App from './App.vue'
import router from './router'
import TablePagination from './components/common/TablePagination.vue'
import PlainText from './components/common/PlainText.vue'
import AiIcon from './components/common/AiIcon.vue'
import './styles.css'

const ElementPlus = makeInstaller([
  ElAlert,
  ElButton,
  ElCard,
  ElCheckbox,
  ElCol,
  ElCollapse,
  ElDatePicker,
  ElDescriptions,
  ElDialog,
  ElDivider,
  ElDropdown,
  ElEmpty,
  ElForm,
  ElIcon,
  ElImage,
  ElInput,
  ElInputNumber,
  ElLink,
  ElLoading,
  ElMessage,
  ElMessageBox,
  ElPagination,
  ElPopover,
  ElProgress,
  ElRadio,
  ElRow,
  ElScrollbar,
  ElSelect,
  ElSkeleton,
  ElSpace,
  ElSwitch,
  ElTable,
  ElTabs,
  ElTag,
  ElTooltip,
  ElUpload,
])

const GLOBAL_ICONS = {
  ArrowDown,
  ArrowRight,
  Box,
  Calendar,
  Camera,
  Check,
  CircleCheckFilled,
  Connection,
  DataAnalysis,
  Document,
  EditPen,
  Expand,
  Filter,
  Fold,
  Histogram,
  Key,
  Loading,
  Odometer,
  OfficeBuilding,
  Plus,
  Right,
  SetUp,
  Stamp,
  TrendCharts,
  UploadFilled,
  User,
  Wallet,
}

const app = createApp(App)
app.component('TablePagination', TablePagination)
app.component('PlainText', PlainText)
app.component('AiIcon', AiIcon)
for (const [name, component] of Object.entries(GLOBAL_ICONS)) {
  app.component(name, component)
}
app.use(router).use(ElementPlus, { locale: zhCn, size: 'small' }).mount('#app')
