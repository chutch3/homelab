class ExternalDependency

  class << self
    def get_or_fetch(name, threshold=30)
      name.downcase!
      Rails.cache.fetch(name, expires_in: threshold.seconds) { refresh_status(name) }
    end

    def fetch_status(name)
      name.downcase!
      status = refresh_status(name)
      Rails.cache.write(name, status, expires_in: 30.seconds)
      status
    end

    def heroku_status
      retrieve_nice_api_status 'https://status.heroku.com/api/v3/current-status'
    end

    def github_status
      statuspage_status 'https://www.githubstatus.com/api/v2/status.json'
    end

    def rubygems_status
      statuspage_status 'https://pclby00q90vc.statuspage.io/api/v2/status.json'
    end

    private

    def statuspage_status(url)
      requester = SynchronousHttpRequester.new(NetHttpBuilder.new)
      response = JSON.parse(requester.retrieve_content(url))
      { status: response.fetch('status').fetch('indicator') }.to_json
    rescue StandardError
      { status: 'unreachable' }.to_json
    end

    def retrieve_nice_api_status url
      begin
        net_http_builder = NetHttpBuilder.new
        content = SynchronousHttpRequester.new(net_http_builder).retrieve_content(url)
      rescue
        content = { 'status' => 'unreachable' }.to_json
      end
      content
    end

    def refresh_status(name)
      send("#{name}_status")
    end
  end
end
