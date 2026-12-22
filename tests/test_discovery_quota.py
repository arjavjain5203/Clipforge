from clipforge.discovery import YouTubeDiscovery


def test_discovery_caps_api_search_requests():
    calls=[]
    class Fake(YouTubeDiscovery):
        def _request(self, endpoint, **params):
            calls.append((endpoint, params))
            return {'items': []}
    fake=Fake('api-key')
    result=fake.discover({'queries':['search one','search two', 'search three'],
                          'channel_ids':['channel1','channel2'],
                          'max_search_requests_per_cycle':2})
    assert result==[]
    assert [c[0] for c in calls]==['search','search']
    assert calls[0][1]['channelId']=='channel1'


def test_discovery_spreads_searches_across_authorized_channels():
    requests=[]
    class Fake(YouTubeDiscovery):
        def _request(self, endpoint, **params):
            requests.append((endpoint, params))
            return {'items': []}
    Fake('api-key').discover({
        'queries': ['stand up comedy', 'comedy podcast', 'funny interview'],
        'channel_ids': ['UC_A', 'UC_B', 'UC_C'],
        'max_search_requests_per_cycle': 5,
    })
    assert [r[1]['channelId'] for r in requests] == ['UC_A', 'UC_B', 'UC_C', 'UC_A', 'UC_B']
    assert [r[1]['q'] for r in requests] == [
        'stand up comedy', 'stand up comedy', 'stand up comedy',
        'comedy podcast', 'comedy podcast',
    ]
