/*!
 * @name 直连可用音源
 * @description 自带搜索与播放，直连 oiapi 公共接口，无需代理/无需 GitHub
 * @version v1.0.0
 */
const { EVENT_NAMES, on, send, request } = globalThis.lx

const API = 'https://oiapi.net/api/Music_163'
const SOURCE = 'oiapi'

const sourceInfo = {
  name: '直连可用音源',
  type: 'music',
  actions: ['musicSearch', 'musicUrl'],
  qualitys: ['128k'],
}

function getJson(url) {
  return new Promise((resolve, reject) => {
    request(url, {
      timeout: 12000,
      headers: { 'User-Agent': 'Mozilla/5.0' },
    }, function (error, response) {
      if (error) return reject(new Error('网络请求失败: ' + error.message))
      try {
        const body = typeof response.body === 'string'
          ? JSON.parse(response.body)
          : response.body
        resolve(body)
      } catch (e) {
        reject(new Error('响应解析失败: ' + e.message))
      }
    })
  })
}

function searchApi(keyword) {
  return getJson(API + '?name=' + encodeURIComponent(keyword))
}

function normalize(item) {
  const singers = Array.isArray(item.singers)
    ? item.singers.map(function (s) { return s && s.name }).filter(Boolean).join('、')
    : ''
  return {
    id: String(item.id || ''),
    name: String(item.name || '未知歌曲'),
    singer: singers || '未知歌手',
    albumName: '',
    duration: 0,
    pic: item.picurl || '',
    _url: item.url || '',
  }
}

async function musicSearch(arg) {
  const keyword = String((arg && arg.keyword) || '').trim()
  if (!keyword) return { isEnd: true, list: [], total: 0 }
  const res = await searchApi(keyword)
  if (!res || res.code !== 0 || !res.data || !Array.isArray(res.data.items)) {
    throw new Error((res && res.message) || '搜索无结果')
  }
  const list = res.data.items.map(normalize)
  return { isEnd: true, total: list.length, list: list }
}

async function musicUrl(arg) {
  const musicInfo = (arg && arg.musicInfo) || {}
  if (musicInfo._url) return musicInfo._url
  const kw = [musicInfo.name, musicInfo.singer].filter(Boolean).join(' ')
  if (!kw) throw new Error('缺少歌曲信息')
  const res = await searchApi(kw)
  const items = (res && res.data && res.data.items) || []
  if (!items.length) throw new Error('未找到可播放链接')
  const hit = items.find(function (it) {
    return String(it.id) === String(musicInfo.id) || (musicInfo.name && it.name === musicInfo.name)
  }) || items[0]
  if (!hit.url) throw new Error('该歌曲暂无直链')
  return hit.url
}

on(EVENT_NAMES.request, function (payload) {
  const source = payload && payload.source
  const action = payload && payload.action
  const info = payload && payload.info
  if (source !== SOURCE) return Promise.reject(new Error('action not support'))
  if (action === 'musicSearch') return musicSearch(info)
  if (action === 'musicUrl') return musicUrl(info)
  return Promise.reject(new Error('action not support'))
})

send(EVENT_NAMES.inited, {
  status: true,
  openDevTools: false,
  sources: { oiapi: sourceInfo },
})
