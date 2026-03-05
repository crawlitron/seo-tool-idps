-- SEO Tool Database Schema

-- Sites table: stores GSC verified sites
CREATE TABLE IF NOT EXISTS sites (
    id SERIAL PRIMARY KEY,
    site_url VARCHAR(500) UNIQUE NOT NULL,
    display_name VARCHAR(255),
    permission_level VARCHAR(50),
    added_at TIMESTAMP DEFAULT NOW(),
    last_fetch TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE
);

-- Search analytics data: core GSC metrics
CREATE TABLE IF NOT EXISTS search_analytics (
    id SERIAL PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    fetch_date DATE NOT NULL,
    query VARCHAR(1000),
    page VARCHAR(2000),
    device VARCHAR(50),
    country VARCHAR(10),
    clicks INTEGER DEFAULT 0,
    impressions INTEGER DEFAULT 0,
    ctr DOUBLE PRECISION DEFAULT 0.0,
    position DOUBLE PRECISION DEFAULT 0.0,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(site_id, fetch_date, query, page, device, country)
);

-- Daily aggregated metrics per site
CREATE TABLE IF NOT EXISTS daily_metrics (
    id SERIAL PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    metric_date DATE NOT NULL,
    total_clicks INTEGER DEFAULT 0,
    total_impressions INTEGER DEFAULT 0,
    avg_ctr DOUBLE PRECISION DEFAULT 0.0,
    avg_position DOUBLE PRECISION DEFAULT 0.0,
    unique_queries INTEGER DEFAULT 0,
    unique_pages INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(site_id, metric_date)
);

-- Page performance tracking
CREATE TABLE IF NOT EXISTS page_performance (
    id SERIAL PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    page_url VARCHAR(2000) NOT NULL,
    fetch_date DATE NOT NULL,
    clicks INTEGER DEFAULT 0,
    impressions INTEGER DEFAULT 0,
    avg_ctr DOUBLE PRECISION DEFAULT 0.0,
    avg_position DOUBLE PRECISION DEFAULT 0.0,
    query_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(site_id, page_url, fetch_date)
);

-- Keyword tracking over time
CREATE TABLE IF NOT EXISTS keyword_tracking (
    id SERIAL PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    keyword VARCHAR(1000) NOT NULL,
    fetch_date DATE NOT NULL,
    clicks INTEGER DEFAULT 0,
    impressions INTEGER DEFAULT 0,
    ctr DOUBLE PRECISION DEFAULT 0.0,
    position DOUBLE PRECISION DEFAULT 0.0,
    best_page VARCHAR(2000),
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(site_id, keyword, fetch_date)
);

-- Sitemaps info
CREATE TABLE IF NOT EXISTS sitemaps (
    id SERIAL PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    sitemap_url VARCHAR(2000) NOT NULL,
    sitemap_type VARCHAR(50),
    last_submitted TIMESTAMP,
    last_downloaded TIMESTAMP,
    is_pending BOOLEAN DEFAULT FALSE,
    warnings INTEGER DEFAULT 0,
    errors INTEGER DEFAULT 0,
    contents_submitted INTEGER DEFAULT 0,
    contents_indexed INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(site_id, sitemap_url)
);

-- Fetch log: track when data was fetched
CREATE TABLE IF NOT EXISTS fetch_log (
    id SERIAL PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    fetch_type VARCHAR(50) NOT NULL,
    start_date DATE,
    end_date DATE,
    rows_fetched INTEGER DEFAULT 0,
    status VARCHAR(50) DEFAULT 'success',
    error_message TEXT,
    fetched_at TIMESTAMP DEFAULT NOW()
);

-- Create indexes for performance
CREATE INDEX IF NOT EXISTS idx_search_analytics_site_date ON search_analytics(site_id, fetch_date);
CREATE INDEX IF NOT EXISTS idx_search_analytics_query ON search_analytics(query);
CREATE INDEX IF NOT EXISTS idx_search_analytics_page ON search_analytics(page);
CREATE INDEX IF NOT EXISTS idx_daily_metrics_site_date ON daily_metrics(site_id, metric_date);
CREATE INDEX IF NOT EXISTS idx_page_performance_site_date ON page_performance(site_id, fetch_date);
CREATE INDEX IF NOT EXISTS idx_keyword_tracking_site_date ON keyword_tracking(site_id, fetch_date);
CREATE INDEX IF NOT EXISTS idx_keyword_tracking_keyword ON keyword_tracking(keyword);
