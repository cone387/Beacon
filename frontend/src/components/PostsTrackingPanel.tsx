import { useState } from 'react'
import {
  Archive,
  BarChart3,
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  Eye,
  Heart,
  History,
  MessageCircle,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Trash2,
  AlertTriangle,
  X,
} from 'lucide-react'
import { api } from '../api/client'
import type { ChannelItem, PostMetricSnapshot, PostTrackingStatus, PublishedPost } from '../types'

interface Props {
  slug: string
  homepageUrl: string
  channels: ChannelItem[]
  posts: PublishedPost[]
  busy: boolean
  setBusy: (b: boolean) => void
  onReload: () => Promise<void>
  onToast: (msg: string) => void
}

type FilterMode = 'active' | 'archived' | 'other' | 'all'

const TRACK_BADGE: Record<PostTrackingStatus, { label: string; cls: string }> = {
  active: { label: '追踪中', cls: 'bg-emerald-50 text-emerald-700' },
  paused: { label: '已暂停', cls: 'bg-amber-50 text-amber-700' },
  archived: { label: '已结束追踪', cls: 'bg-slate-100 text-slate-600' },
  deleted: { label: '帖子异常/已删', cls: 'bg-rose-50 text-rose-700' },
}

export function buildClientUtmUrl(baseUrl: string, channelKey: string, slug: string): string {
  const base = (baseUrl || '').trim()
  if (!base) return ''
  try {
    const u = new URL(base)
    const today = new Date().toISOString().slice(0, 10).replace(/-/g, '')
    u.searchParams.set('utm_source', channelKey || 'community')
    u.searchParams.set('utm_medium', 'community')
    u.searchParams.set('utm_campaign', `${slug}_${today}`)
    return u.toString()
  } catch {
    return ''
  }
}

export function PostsTrackingPanel({
  slug,
  homepageUrl,
  channels,
  posts,
  busy,
  setBusy,
  onReload,
  onToast,
}: Props) {
  const [filter, setFilter] = useState<FilterMode>('active')
  const [showNewPost, setShowNewPost] = useState(false)
  const [newPost, setNewPost] = useState({
    channel_key: channels[0]?.channel_key || 'v2ex',
    title: '',
    post_url: '',
    track_days: 7,
    notes: '',
    update_channel: true,
  })

  const [snapTarget, setSnapTarget] = useState<PublishedPost | null>(null)
  const [snapForm, setSnapForm] = useState({
    is_alive: true,
    views: 0,
    likes: 0,
    bookmarks: 0,
    comments: 0,
    shares: 0,
    clicks: 0,
    commentsText: '',
    syncToFeedback: true,
  })

  const [expandedHistoryId, setExpandedHistoryId] = useState<number | null>(null)
  const [historyMap, setHistoryMap] = useState<Record<number, PostMetricSnapshot[]>>({})

  const activePosts = posts.filter((p) => p.tracking_status === 'active')
  const archivedPosts = posts.filter((p) => p.tracking_status === 'archived')
  const otherPosts = posts.filter((p) => p.tracking_status === 'paused' || p.tracking_status === 'deleted')

  const visiblePosts =
    filter === 'active'
      ? activePosts
      : filter === 'archived'
        ? archivedPosts
        : filter === 'other'
          ? otherPosts
          : posts

  const totalViews = posts.reduce((acc, p) => acc + p.latest_views, 0)
  const totalLikes = posts.reduce((acc, p) => acc + p.latest_likes, 0)
  const totalComments = posts.reduce((acc, p) => acc + p.latest_comments, 0)
  const totalStarDelta = posts.reduce((acc, p) => acc + p.star_delta_7d, 0)

  const previewUtm = buildClientUtmUrl(homepageUrl, newPost.channel_key, slug)

  const handleCopy = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text)
      onToast(`已复制 ${label}`)
    } catch {
      onToast('复制失败，请检查浏览器剪贴板权限')
    }
  }

  const handleCollectAll = async () => {
    setBusy(true)
    try {
      const res = await api.collectAllPosts(slug)
      await onReload()
      onToast(`刷新完成：更新 ${res.collected} 篇，跳过需手动查看平台 ${res.skipped} 篇`)
    } catch (err) {
      onToast(`刷新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCollectOne = async (p: PublishedPost) => {
    setBusy(true)
    try {
      const updated = await api.collectPost(slug, p.id)
      await onReload()
      if (updated.last_error) {
        onToast(updated.last_error)
      } else {
        onToast(`已更新「${updated.title || updated.channel_label}」最新互动数据`)
      }
    } catch (err) {
      onToast(`刷新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreatePost = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api.createPost(slug, {
        channel_key: newPost.channel_key,
        title: newPost.title,
        post_url: newPost.post_url,
        utm_url: previewUtm,
        track_days: newPost.track_days,
        notes: newPost.notes,
        update_channel: newPost.update_channel,
      })
      setShowNewPost(false)
      setNewPost({
        channel_key: channels[0]?.channel_key || 'v2ex',
        title: '',
        post_url: '',
        track_days: 7,
        notes: '',
        update_channel: true,
      })
      await onReload()
      onToast('已添加帖子并开启 7 天数据追踪')
    } catch (err) {
      onToast(`添加失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const openSnapshotModal = (p: PublishedPost) => {
    setSnapTarget(p)
    setSnapForm({
      is_alive: p.is_alive,
      views: p.latest_views,
      likes: p.latest_likes,
      bookmarks: p.latest_bookmarks,
      comments: p.latest_comments,
      shares: p.latest_shares,
      clicks: p.latest_clicks,
      commentsText: '',
      syncToFeedback: true,
    })
  }

  const handleAddSnapshot = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!snapTarget) return
    setBusy(true)
    try {
      const commentsList = snapForm.commentsText
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean)
      await api.addPostSnapshot(slug, snapTarget.id, {
        is_alive: snapForm.is_alive,
        views: Number(snapForm.views) || 0,
        likes: Number(snapForm.likes) || 0,
        bookmarks: Number(snapForm.bookmarks) || 0,
        comments: Number(snapForm.comments) || 0,
        shares: Number(snapForm.shares) || 0,
        clicks: Number(snapForm.clicks) || 0,
        new_comments: commentsList,
        sync_comments_to_feedback: snapForm.syncToFeedback && commentsList.length > 0,
      })
      setSnapTarget(null)
      await onReload()
      onToast(
        commentsList.length > 0 && snapForm.syncToFeedback
          ? `已更新数据，并同步 ${commentsList.length} 条新评论到用户反馈`
          : '已更新帖子数据',
      )
    } catch (err) {
      onToast(`更新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleToggleHistory = async (postId: number) => {
    if (expandedHistoryId === postId) {
      setExpandedHistoryId(null)
      return
    }
    setExpandedHistoryId(postId)
    try {
      const snaps = await api.listPostSnapshots(slug, postId)
      setHistoryMap((prev) => ({ ...prev, [postId]: snaps }))
    } catch (err) {
      onToast(`加载历史记录失败: ${(err as Error).message}`)
    }
  }

  const handleStatusChange = async (p: PublishedPost, tracking_status: PostTrackingStatus) => {
    setBusy(true)
    try {
      await api.updatePost(slug, p.id, { tracking_status })
      await onReload()
      onToast(`已更新帖子追踪状态为：${TRACK_BADGE[tracking_status].label}`)
    } catch (err) {
      onToast(`更新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleDeletePost = async (p: PublishedPost) => {
    if (!window.confirm(`确认删除帖子追踪记录「${p.title || p.post_url}」？`)) return
    setBusy(true)
    try {
      await api.deletePost(slug, p.id)
      await onReload()
      onToast('已删除帖子追踪记录')
    } catch (err) {
      onToast(`删除失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      {/* Summary Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="text-[11px] text-slate-500">追踪中帖子</div>
          <div className="mt-1 text-xl font-bold text-slate-900">
            {activePosts.length}
            <span className="ml-1 text-xs font-normal text-slate-400">/ {posts.length}</span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="text-[11px] text-slate-500">累计曝光 / 浏览</div>
          <div className="mt-1 text-xl font-bold text-slate-900">{totalViews}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="text-[11px] text-slate-500">累计点赞</div>
          <div className="mt-1 text-xl font-bold text-slate-900">{totalLikes}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="text-[11px] text-slate-500">累计评论</div>
          <div className="mt-1 text-xl font-bold text-slate-900">{totalComments}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="text-[11px] text-slate-500">关联 Star 增量</div>
          <div className="mt-1 text-xl font-bold text-indigo-600">+{totalStarDelta}</div>
        </div>
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5 text-xs">
          {(
            [
              ['active', `追踪中 (${activePosts.length})`],
              ['archived', `已结束 (${archivedPosts.length})`],
              ['other', `暂停/异常 (${otherPosts.length})`],
              ['all', `全部 (${posts.length})`],
            ] as [FilterMode, string][]
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => setFilter(k)}
              className={`rounded-full px-3 py-1 font-medium transition ${
                filter === k
                  ? 'bg-slate-900 text-white'
                  : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy || activePosts.length === 0}
            onClick={handleCollectAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} />
            刷新全部数据
          </button>
          <button
            type="button"
            onClick={() => setShowNewPost(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" />
            补录外部帖子
          </button>
        </div>
      </div>

      {/* Posts List */}
      {visiblePosts.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-10 text-center text-sm text-slate-400">
          {posts.length === 0
            ? '暂无追踪中的帖子。Agent 自动发布后会自动同步到这里并跟踪 7 天数据；若你在外部手动发了帖，也可点右上角「补录外部帖子」。'
            : '当前筛选条件下暂无帖子。'}
        </div>
      ) : (
        <div className="space-y-3">
          {visiblePosts.map((p) => {
            const badge = TRACK_BADGE[p.tracking_status] || TRACK_BADGE.active
            const history = historyMap[p.id] || []
            return (
              <div key={p.id} className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                        {p.channel_label || p.channel_key}
                      </span>
                      <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${badge.cls}`}>
                        {badge.label}
                        {p.tracking_status === 'active' && p.remaining_track_days > 0
                          ? ` · 剩 ${p.remaining_track_days} 天结束`
                          : ''}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-500">
                        {p.supports_auto_collect ? '自动抓取数据' : '需手动更新'}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <a
                        href={p.post_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-sm font-semibold text-slate-900 hover:text-indigo-600"
                      >
                        {p.title || p.post_url}
                        <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                      </a>
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        发布于 {new Date(p.published_at).toLocaleString()}（已发布 {p.age_hours}h）
                      </span>
                      {p.last_checked_at && (
                        <span>最近更新：{new Date(p.last_checked_at).toLocaleString()}</span>
                      )}
                      {p.utm_url && (
                        <button
                          type="button"
                          onClick={() => handleCopy(p.utm_url, 'UTM 归因链接')}
                          className="inline-flex items-center gap-1 text-indigo-600 hover:underline"
                        >
                          <Copy className="h-3 w-3" /> 复制 UTM 链接
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                {/* Metrics Row */}
                <div className="mt-3 grid grid-cols-3 gap-2 sm:grid-cols-6">
                  {[
                    { label: '浏览/曝光', value: p.latest_views, icon: Eye },
                    { label: '点赞', value: p.latest_likes, icon: Heart },
                    { label: '收藏', value: p.latest_bookmarks, icon: CheckCircle2 },
                    { label: '评论', value: p.latest_comments, icon: MessageCircle },
                    { label: 'UTM 点击', value: p.latest_clicks, icon: BarChart3 },
                    { label: '7d Star 增量', value: `+${p.star_delta_7d}`, icon: BarChart3 },
                  ].map(({ label, value }) => (
                    <div key={label} className="rounded-xl bg-slate-50 px-2.5 py-2">
                      <div className="text-[10px] text-slate-400">{label}</div>
                      <div className="mt-0.5 text-sm font-bold text-slate-800">{value}</div>
                    </div>
                  ))}
                </div>

                {p.last_error && (
                  <div className="mt-2.5 flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{p.last_error}</span>
                  </div>
                )}

                {/* Action Bar */}
                <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-2.5 text-xs">
                  {p.supports_auto_collect && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleCollectOne(p)}
                      className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      <RefreshCw className="h-3 w-3" /> 刷新数据
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => openSnapshotModal(p)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <BarChart3 className="h-3 w-3" /> 手动更新 / 录入评论
                  </button>
                  <button
                    type="button"
                    onClick={() => handleToggleHistory(p.id)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-slate-600 hover:bg-slate-50"
                  >
                    <History className="h-3 w-3" /> 历史记录 ({p.snapshots_count})
                  </button>

                  <div className="ml-auto flex items-center gap-1.5">
                    {p.tracking_status === 'active' ? (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleStatusChange(p, 'paused')}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-slate-600 hover:bg-slate-50"
                        >
                          <Pause className="h-3 w-3" /> 暂停
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleStatusChange(p, 'archived')}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-slate-600 hover:bg-slate-50"
                        >
                          <Archive className="h-3 w-3" /> 结束追踪
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleStatusChange(p, 'active')}
                        className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-emerald-700 hover:bg-emerald-100"
                      >
                        <Play className="h-3 w-3" /> 恢复追踪
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDeletePost(p)}
                      className="rounded-md border border-rose-100 p-1 text-rose-500 hover:bg-rose-50"
                      title="删除记录"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {/* Expandable Snapshots History */}
                {expandedHistoryId === p.id && (
                  <div className="mt-3 rounded-xl border border-slate-100 bg-slate-50 p-3 text-xs">
                    {history.length === 0 ? (
                      <div className="text-slate-400">暂无历史记录，点击「刷新数据」或「手动更新」即可记录首条数据。</div>
                    ) : (
                      <div className="space-y-2">
                        {history.map((s) => {
                          const recentComments = Array.isArray(s.extra_data?.recent_comments)
                            ? (s.extra_data.recent_comments as string[])
                            : []
                          return (
                            <div key={s.id} className="rounded-lg bg-white p-2.5 border border-slate-100">
                              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                                <span className="font-mono text-slate-500">
                                  {new Date(s.recorded_at).toLocaleString()}
                                </span>
                                <span className="text-slate-700">
                                  浏览 {s.views} · 赞 {s.likes} · 藏 {s.bookmarks} · 评 {s.comments} · 点击 {s.clicks}
                                </span>
                              </div>
                              {recentComments.length > 0 && (
                                <div className="mt-1.5 space-y-1 border-t border-slate-100 pt-1.5 text-[11px] text-slate-600">
                                  {recentComments.map((c, idx) => (
                                    <div key={idx} className="truncate">
                                      💬 {c}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* Modal: Register New Tracked Post */}
      {showNewPost && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleCreatePost} className="w-full max-w-md space-y-3 rounded-2xl bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">补录外部帖子</h2>
              <button type="button" onClick={() => setShowNewPost(false)} className="text-slate-400 hover:text-slate-700">
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="text-[11px] text-slate-500">
              由 Agent 自动发布的帖子会自动回填到这里，无需手填；这里仅用于补录你自己手动发的帖子。
            </p>
            <div className="grid grid-cols-2 gap-2">
              <select
                value={newPost.channel_key}
                onChange={(e) => setNewPost({ ...newPost, channel_key: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              >
                {channels.map((c) => (
                  <option key={c.channel_key} value={c.channel_key}>
                    {c.label}
                  </option>
                ))}
                <option value="other">其他自媒体</option>
              </select>
              <input
                type="number"
                min={1}
                max={90}
                value={newPost.track_days}
                onChange={(e) => setNewPost({ ...newPost, track_days: Number(e.target.value) || 7 })}
                placeholder="追踪天数"
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <input
              placeholder="帖子标题（便于复盘辨认）"
              value={newPost.title}
              onChange={(e) => setNewPost({ ...newPost, title: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              required
              type="url"
              placeholder="已发布帖子 URL（如 https://linux.do/t/...）"
              value={newPost.post_url}
              onChange={(e) => setNewPost({ ...newPost, post_url: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            {previewUtm && (
              <div className="rounded-lg border border-indigo-100 bg-indigo-50/60 p-2.5 text-[11px]">
                <div className="flex items-center justify-between text-indigo-800">
                  <span className="font-medium">推荐带 UTM 归因的官网链接：</span>
                  <button
                    type="button"
                    onClick={() => handleCopy(previewUtm, 'UTM 链接')}
                    className="inline-flex items-center gap-1 font-medium text-indigo-600 hover:underline"
                  >
                    <Copy className="h-3 w-3" /> 复制
                  </button>
                </div>
                <div className="mt-1 truncate font-mono text-indigo-700">{previewUtm}</div>
              </div>
            )}
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={newPost.update_channel}
                onChange={(e) => setNewPost({ ...newPost, update_channel: e.target.checked })}
                className="rounded border-slate-300"
              />
              同步更新该平台防刷屏间隔并在趋势图打上标记
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewPost(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                保存并追踪
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal: Manual Snapshot & Comment Import */}
      {snapTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleAddSnapshot} className="w-full max-w-md space-y-3 rounded-2xl bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">手动更新数据 · {snapTarget.channel_label}</h2>
              <button type="button" onClick={() => setSnapTarget(null)} className="text-slate-400 hover:text-slate-700">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid grid-cols-3 gap-2">
              {(
                [
                  ['views', '浏览/曝光'],
                  ['likes', '点赞'],
                  ['bookmarks', '收藏'],
                  ['comments', '评论数'],
                  ['shares', '转发'],
                  ['clicks', 'UTM 点击'],
                ] as const
              ).map(([field, label]) => (
                <label key={field} className="block text-xs text-slate-600">
                  <span className="mb-1 block">{label}</span>
                  <input
                    type="number"
                    min={0}
                    value={snapForm[field]}
                    onChange={(e) => setSnapForm({ ...snapForm, [field]: Number(e.target.value) || 0 })}
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-base sm:text-sm"
                  />
                </label>
              ))}
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={snapForm.is_alive}
                onChange={(e) => setSnapForm({ ...snapForm, is_alive: e.target.checked })}
              />
              帖子正常可见（取消勾选则标记为被删/异常）
            </label>
            <div>
              <label className="mb-1 block text-xs text-slate-600">精选新评论 / 用户痛点（每行一条，可选）</label>
              <textarea
                rows={3}
                placeholder="粘贴评论区的真实反馈，可一键进入反馈池..."
                value={snapForm.commentsText}
                onChange={(e) => setSnapForm({ ...snapForm, commentsText: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={snapForm.syncToFeedback}
                onChange={(e) => setSnapForm({ ...snapForm, syncToFeedback: e.target.checked })}
              />
              自动将上方评论同步加入「用户反馈」
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setSnapTarget(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                保存数据
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
