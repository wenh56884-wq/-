// web/src/utils/echarts.js
// 职责：按需注册图表与组件，避免把整包 ECharts（823KB）打进三个用到图表的页面。
// 新增图表类型时在这里补注册，不要在页面里改回 import 'echarts'。

import * as echarts from 'echarts/core'
import {
  BarChart,
  HeatmapChart,
  LineChart,
  MapChart,
  RadarChart,
  ScatterChart
} from 'echarts/charts'
import {
  GeoComponent,
  GridComponent,
  LegendComponent,
  RadarComponent,
  TooltipComponent,
  VisualMapComponent
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  BarChart,
  HeatmapChart,
  LineChart,
  MapChart,
  RadarChart,
  ScatterChart,
  GeoComponent,
  GridComponent,
  LegendComponent,
  RadarComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer
])

export default echarts
