import { init, use } from 'echarts/core'
import { FunnelChart, PieChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

// 两处图表共用按需注册，避免将整套图表类型打进入口包。
use([PieChart, FunnelChart, TooltipComponent, CanvasRenderer])

export { init }
