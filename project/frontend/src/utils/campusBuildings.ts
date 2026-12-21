export interface CampusBuildingNode {
  id: string
  title: string
  short: string
  x: number
  y: number
  group: 'dorm' | 'teaching' | 'training' | 'lab' | 'life' | 'sport' | 'library' | 'service' | 'gate'
}

export const campusBuildingNodes: CampusBuildingNode[] = [
  { id: 'gate-east', title: '东门', short: '东', x: 13.15, y: 30.08, group: 'gate' },
  { id: 'gate-north', title: '北门', short: '北', x: 48, y: 8, group: 'gate' },
  { id: 'gate-south', title: '南门', short: '南', x: 50, y: 89, group: 'gate' },
  { id: 'gate-west', title: '西门', short: '西', x: 8, y: 51, group: 'gate' },
  { id: 'dorm-phase-3', title: '三期宿舍', short: '三舍', x: 34.71, y: 15.59, group: 'dorm' },
  { id: 'dorm-29-30', title: '29–30 栋宿舍', short: '29舍', x: 52.55, y: 11.8, group: 'dorm' },
  { id: 'dorm-26-28', title: '26–28 栋宿舍', short: '26舍', x: 85.63, y: 24.42, group: 'dorm' },
  { id: 'dorm-5-7', title: '一期宿舍 5–7 栋', short: '5舍', x: 23.68, y: 42.21, group: 'dorm' },
  { id: 'dorm-4', title: '一期宿舍 4 栋', short: '4舍', x: 20.25, y: 45.88, group: 'dorm' },
  { id: 'dorm-1-4', title: '一期宿舍 1–4 栋', short: '1舍', x: 17.45, y: 49.78, group: 'dorm' },
  { id: 'dorm-phase-2', title: '二期宿舍', short: '二舍', x: 61.28, y: 63.67, group: 'dorm' },
  { id: 'dorm-phase-5', title: '五期宿舍', short: '五舍', x: 80.11, y: 57.63, group: 'dorm' },
  { id: 'teaching-j1', title: 'J1 教学楼', short: 'J1', x: 30.25, y: 66.36, group: 'teaching' },
  { id: 'teaching-j2', title: 'J2 教学楼', short: 'J2', x: 33.74, y: 61.53, group: 'teaching' },
  { id: 'teaching-j3', title: 'J3 教学楼', short: 'J3', x: 37.84, y: 55.49, group: 'teaching' },
  { id: 'teaching-j4', title: 'J4 教学楼', short: 'J4', x: 58.45, y: 19.98, group: 'teaching' },
  { id: 'lab-s1', title: 'S1 实验楼', short: 'S1', x: 45, y: 27, group: 'lab' },
  { id: 'lab-s2', title: 'S2 实验楼', short: 'S2', x: 47.5, y: 29.2, group: 'lab' },
  { id: 'lab-s3', title: 'S3 实验楼', short: 'S3', x: 50, y: 31.3, group: 'lab' },
  { id: 'lab-s4', title: 'S4 实验楼', short: 'S4', x: 52.49, y: 28.59, group: 'lab' },
  { id: 'training-s5', title: 'S5 实训楼', short: 'S5', x: 71.5, y: 63.8, group: 'training' },
  { id: 'training-s6', title: 'S6 实训楼', short: 'S6', x: 73.2, y: 64.8, group: 'training' },
  { id: 'training-s7', title: 'S7 实训楼', short: 'S7', x: 75, y: 65.7, group: 'training' },
  { id: 'training-s8', title: 'S8 实训楼', short: 'S8', x: 76.8, y: 66.4, group: 'training' },
  { id: 'training-s9', title: 'S9 实训楼', short: 'S9', x: 78.6, y: 67.2, group: 'training' },
  { id: 'training-s10', title: 'S10 实训楼', short: 'S10', x: 80.17, y: 66.9, group: 'training' },
  { id: 'library', title: '图书馆', short: '图书', x: 55.65, y: 38.47, group: 'library' },
  { id: 'canteen-1', title: '第一饭堂', short: '一饭', x: 17, y: 61.5, group: 'life' },
  { id: 'canteen-2', title: '第二饭堂', short: '二饭', x: 19.5, y: 64.2, group: 'life' },
  { id: 'canteen-3', title: '第三饭堂', short: '三饭', x: 33, y: 45, group: 'life' },
  { id: 'canteen-4', title: '第四饭堂', short: '四饭', x: 48, y: 52, group: 'life' },
  { id: 'canteen-5', title: '第五饭堂', short: '五饭', x: 62, y: 55, group: 'life' },
  { id: 'canteen-6', title: '第六饭堂', short: '六饭', x: 69.45, y: 41.88, group: 'life' },
  { id: 'sports-center', title: '体育中心', short: '体育', x: 65, y: 76, group: 'sport' },
  { id: 'sports-west', title: '西运动场', short: '西场', x: 36, y: 82, group: 'sport' },
  { id: 'student-service', title: '学生服务中心', short: '服务', x: 42, y: 44, group: 'service' },
  { id: 'clinic', title: '校医院', short: '医院', x: 12, y: 52, group: 'service' },
  { id: 'bus-hub', title: '校园巴士枢纽', short: '巴士', x: 52, y: 84, group: 'service' },
  { id: 'training-plaza', title: '实训中心广场', short: '实训', x: 86, y: 70, group: 'training' },
  { id: 'innovation-workshop', title: '创新工坊', short: '创新', x: 75, y: 49, group: 'service' },
]